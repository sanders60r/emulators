/* me7emu_j2534.c - J2534-1 v04.04 PassThru driver for the ME7 emulator.
 *
 * A thin driver: every PassThru call is sent over TCP to vj2534/server.py (127.0.0.1:34534,
 * or the port in the ME7EMU_PORT environment variable; copies named me9emu_j2534.dll / densoemu_j2534.dll go to
 * 34535 / 34536), which runs the emulated ECM on its
 * CAN bus. Build it 32-bit for Antler (build_dll.bat); register it with register.reg.
 *
 * Wire format (little endian):
 *   request : u32 length (op + body), u32 op, body
 *   reply   : u32 length (status + body), i32 status, body
 *   PASSTHRU_MSG on the wire: ProtocolID, RxStatus, TxFlags, Timestamp, DataSize, ExtraDataIndex
 *   (6 x u32), then DataSize bytes.
 *
 * Also builds on Linux (gcc -shared) so the same code can be tested against the server there.
 */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#define EXPORT __declspec(dllexport)
#define CALLCONV __stdcall
typedef SOCKET sock_t;
#define BADSOCK INVALID_SOCKET
#define closesock closesocket
static CRITICAL_SECTION g_cs; static int g_cs_init;
static void lock(void) { if (!g_cs_init) { InitializeCriticalSection(&g_cs); g_cs_init = 1; } EnterCriticalSection(&g_cs); }
static void unlock(void) { LeaveCriticalSection(&g_cs); }
#else
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <pthread.h>
#define EXPORT __attribute__((visibility("default")))
#define CALLCONV
typedef int sock_t;
#define BADSOCK (-1)
#define closesock close
static pthread_mutex_t g_mx = PTHREAD_MUTEX_INITIALIZER;
static void lock(void) { pthread_mutex_lock(&g_mx); }
static void unlock(void) { pthread_mutex_unlock(&g_mx); }
#endif
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    unsigned long ProtocolID, RxStatus, TxFlags, Timestamp, DataSize, ExtraDataIndex;
    unsigned char Data[4128];
} PASSTHRU_MSG;
typedef struct { unsigned long Parameter, Value; } SCONFIG;
typedef struct { unsigned long NumOfParams; SCONFIG *ConfigPtr; } SCONFIG_LIST;

enum { STATUS_NOERROR = 0, ERR_NOT_SUPPORTED = 1, ERR_INVALID_CHANNEL_ID = 2, ERR_NULL_PARAMETER = 4,
       ERR_FAILED = 7, ERR_DEVICE_NOT_CONNECTED = 8, ERR_TIMEOUT = 9, ERR_INVALID_DEVICE_ID = 0x1A };
enum { GET_CONFIG = 1, SET_CONFIG = 2, READ_VBATT = 3, READ_PROG_VOLTAGE = 0xE };
enum { OP_OPEN = 1, OP_CLOSE, OP_CONNECT, OP_DISCONNECT, OP_READ, OP_WRITE, OP_START_PERIODIC,
       OP_STOP_PERIODIC, OP_START_FILTER, OP_STOP_FILTER, OP_SET_PROG_V, OP_IOCTL, OP_INFO };

static sock_t g_sock = BADSOCK;
static char g_err[256] = "";
#define MSG_WIRE 24

static void set_err(const char *s) { strncpy(g_err, s, sizeof(g_err) - 1); g_err[sizeof(g_err) - 1] = 0; }

/* growable byte buffer */
typedef struct { unsigned char *p; size_t n, cap; } buf_t;
static void put(buf_t *b, const void *d, size_t n) {
    if (b->n + n > b->cap) { b->cap = (b->n + n) * 2 + 64; b->p = (unsigned char *)realloc(b->p, b->cap); }
    memcpy(b->p + b->n, d, n); b->n += n;
}
static void put32(buf_t *b, uint32_t v) { unsigned char t[4] = { (unsigned char)v, (unsigned char)(v >> 8), (unsigned char)(v >> 16), (unsigned char)(v >> 24) }; put(b, t, 4); }
static uint32_t get32(const unsigned char *p) { return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24); }
static void put_msg(buf_t *b, const PASSTHRU_MSG *m) {
    unsigned long n = m->DataSize > sizeof(m->Data) ? sizeof(m->Data) : m->DataSize;
    put32(b, m->ProtocolID); put32(b, m->RxStatus); put32(b, m->TxFlags); put32(b, m->Timestamp);
    put32(b, n); put32(b, m->ExtraDataIndex); put(b, m->Data, n);
}

static int send_all(const unsigned char *p, size_t n) {
    while (n) { int k = send(g_sock, (const char *)p, (int)n, 0); if (k <= 0) return 0; p += k; n -= k; }
    return 1;
}
static int recv_all(unsigned char *p, size_t n) {
    while (n) { int k = recv(g_sock, (char *)p, (int)n, 0); if (k <= 0) return 0; p += k; n -= k; }
    return 1;
}

/* The server port. Copies of this DLL named for another emulator go to that emulator's own port,
 * whatever ME7EMU_PORT says: a name with "me9" -> 34535 (--ecu me9), "denso" -> 34536 (--ecu denso).
 * Any other name (me7emu_j2534.dll): ME7EMU_PORT, else 34534. */
static int server_port(void) {
    const char *ps = getenv("ME7EMU_PORT");
#ifdef _WIN32
    HMODULE self = NULL; char path[MAX_PATH] = ""; char *base, *c;
    if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                           (LPCSTR)&server_port, &self) && GetModuleFileNameA(self, path, MAX_PATH)) {
        base = strrchr(path, '\\'); base = base ? base + 1 : path;
        for (c = base; *c; ++c) if (*c >= 'A' && *c <= 'Z') *c = (char)(*c + 32);
        if (strstr(base, "me9")) return 34535;
        if (strstr(base, "denso")) return 34536;
    }
#endif
    return ps ? atoi(ps) : 34534;
}

static int connect_server(void) {
    struct sockaddr_in a; int one = 1;
#ifdef _WIN32
    static int wsa; if (!wsa) { WSADATA w; WSAStartup(MAKEWORD(2, 2), &w); wsa = 1; }
#endif
    if (g_sock != BADSOCK) return 1;
    g_sock = socket(AF_INET, SOCK_STREAM, 0);
    if (g_sock == BADSOCK) return 0;
    memset(&a, 0, sizeof(a)); a.sin_family = AF_INET; a.sin_port = htons((unsigned short)server_port());
    a.sin_addr.s_addr = htonl(0x7F000001);
    if (connect(g_sock, (struct sockaddr *)&a, sizeof(a)) != 0) { closesock(g_sock); g_sock = BADSOCK; return 0; }
    setsockopt(g_sock, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof(one));
    return 1;
}

/* One request/reply. On success *rep (malloc'd, caller frees) holds the reply body. */
static long call(uint32_t op, buf_t *body, unsigned char **rep, size_t *replen) {
    buf_t req = { 0 }; unsigned char hdr[8]; uint32_t ln; long st;
    *rep = NULL; *replen = 0;
    if (g_sock == BADSOCK) { set_err("ME7 emulator: not connected (is vj2534/server.py running?)"); return ERR_DEVICE_NOT_CONNECTED; }
    put32(&req, 4 + (uint32_t)(body ? body->n : 0)); put32(&req, op);
    if (body && body->n) put(&req, body->p, body->n);
    if (!send_all(req.p, req.n) || !recv_all(hdr, 8)) {
        free(req.p); closesock(g_sock); g_sock = BADSOCK;
        set_err("ME7 emulator: lost the connection to the emulator"); return ERR_DEVICE_NOT_CONNECTED;
    }
    free(req.p);
    ln = get32(hdr); st = (long)(int32_t)get32(hdr + 4);
    if (ln > 4) {
        *replen = ln - 4; *rep = (unsigned char *)malloc(*replen);
        if (!recv_all(*rep, *replen)) { closesock(g_sock); g_sock = BADSOCK; free(*rep); *rep = NULL; return ERR_DEVICE_NOT_CONNECTED; }
    }
    if (st != STATUS_NOERROR) {
        char t[160]; const char *what =
            st == 0x0E ? "device in use: another program has the ME7 Emulator cable open" :
            st == 0x10 ? "no message received" : st == 0x09 ? "timeout" :
            st == 0x02 ? "invalid channel" : st == 0x0B ? "invalid periodic interval" :
            st == 0x16 ? "invalid filter id" : st == 0x0D ? "invalid message id" :
            st == 0x08 ? "the device was not opened by this program" : "request failed";
        snprintf(t, sizeof(t), "ME7 emulator: %s (error 0x%02lX)", what, (unsigned long)st); set_err(t);
    }
    return st;
}

static long simple(uint32_t op, int n, uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3, unsigned long *out) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl; long st; uint32_t v[4] = { a0, a1, a2, a3 }; int i;
    for (i = 0; i < n; ++i) put32(&b, v[i]);
    lock(); st = call(op, &b, &rep, &rl); unlock();
    if (st == STATUS_NOERROR && out && rl >= 4) *out = get32(rep);
    free(b.p); free(rep); return st;
}

EXPORT long CALLCONV PassThruOpen(void *pName, unsigned long *pDeviceID) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl; long st;
    (void)pName;
    if (!pDeviceID) return ERR_NULL_PARAMETER;
    lock();
    if (!connect_server()) {
        char t[160]; const int port = server_port();
        unlock();
        snprintf(t, sizeof(t), "Emulator cable: nothing listening on 127.0.0.1:%d - start %s first", port,
                 port == 34535 ? "vj2534/run_server_me9.bat" : port == 34536 ? "vj2534/run_server_denso.bat" : "vj2534/server.py");
        set_err(t);
        return ERR_DEVICE_NOT_CONNECTED;
    }
    st = call(OP_OPEN, &b, &rep, &rl);
    if (st != STATUS_NOERROR && g_sock != BADSOCK) { closesock(g_sock); g_sock = BADSOCK; }   /* not ours: let go */
    unlock();
    if (st == STATUS_NOERROR && rl >= 4) *pDeviceID = get32(rep);
    free(rep); return st;
}

EXPORT long CALLCONV PassThruClose(unsigned long DeviceID) {
    long st = simple(OP_CLOSE, 1, DeviceID, 0, 0, 0, NULL);
    lock(); if (g_sock != BADSOCK) { closesock(g_sock); g_sock = BADSOCK; } unlock();
    return st;
}

EXPORT long CALLCONV PassThruConnect(unsigned long DeviceID, unsigned long ProtocolID, unsigned long Flags,
                                     unsigned long BaudRate, unsigned long *pChannelID) {
    if (!pChannelID) return ERR_NULL_PARAMETER;
    return simple(OP_CONNECT, 4, DeviceID, ProtocolID, Flags, BaudRate, pChannelID);
}

EXPORT long CALLCONV PassThruDisconnect(unsigned long ChannelID) {
    return simple(OP_DISCONNECT, 1, ChannelID, 0, 0, 0, NULL);
}

EXPORT long CALLCONV PassThruReadMsgs(unsigned long ChannelID, PASSTHRU_MSG *pMsg, unsigned long *pNumMsgs,
                                      unsigned long Timeout) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl, o; long st; unsigned long n, i;
    if (!pMsg || !pNumMsgs) return ERR_NULL_PARAMETER;
    put32(&b, ChannelID); put32(&b, *pNumMsgs); put32(&b, Timeout);
    lock(); st = call(OP_READ, &b, &rep, &rl); unlock();
    free(b.p);
    n = (rep && rl >= 4) ? get32(rep) : 0;
    for (i = 0, o = 4; i < n && o + MSG_WIRE <= rl && i < *pNumMsgs; ++i) {
        PASSTHRU_MSG *m = &pMsg[i]; unsigned long ds;
        memset(m, 0, sizeof(*m) - sizeof(m->Data));
        m->ProtocolID = get32(rep + o); m->RxStatus = get32(rep + o + 4); m->TxFlags = get32(rep + o + 8);
        m->Timestamp = get32(rep + o + 12); ds = get32(rep + o + 16); m->ExtraDataIndex = ds;
        o += MSG_WIRE;
        if (ds > sizeof(m->Data) || o + ds > rl) break;
        m->DataSize = ds; memcpy(m->Data, rep + o, ds); o += ds;
    }
    *pNumMsgs = i;
    free(rep); return st;
}

EXPORT long CALLCONV PassThruWriteMsgs(unsigned long ChannelID, PASSTHRU_MSG *pMsg, unsigned long *pNumMsgs,
                                       unsigned long Timeout) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl; long st; unsigned long i;
    if (!pMsg || !pNumMsgs) return ERR_NULL_PARAMETER;
    put32(&b, ChannelID); put32(&b, Timeout); put32(&b, *pNumMsgs);
    for (i = 0; i < *pNumMsgs; ++i) put_msg(&b, &pMsg[i]);
    lock(); st = call(OP_WRITE, &b, &rep, &rl); unlock();
    *pNumMsgs = (rep && rl >= 4) ? get32(rep) : 0;
    free(b.p); free(rep); return st;
}

EXPORT long CALLCONV PassThruStartPeriodicMsg(unsigned long ChannelID, PASSTHRU_MSG *pMsg, unsigned long *pMsgID,
                                              unsigned long TimeInterval) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl; long st;
    if (!pMsg || !pMsgID) return ERR_NULL_PARAMETER;
    put32(&b, ChannelID); put32(&b, TimeInterval); put_msg(&b, pMsg);
    lock(); st = call(OP_START_PERIODIC, &b, &rep, &rl); unlock();
    if (st == STATUS_NOERROR && rl >= 4) *pMsgID = get32(rep);
    free(b.p); free(rep); return st;
}

EXPORT long CALLCONV PassThruStopPeriodicMsg(unsigned long ChannelID, unsigned long MsgID) {
    return simple(OP_STOP_PERIODIC, 2, ChannelID, MsgID, 0, 0, NULL);
}

EXPORT long CALLCONV PassThruStartMsgFilter(unsigned long ChannelID, unsigned long FilterType, PASSTHRU_MSG *pMaskMsg,
                                            PASSTHRU_MSG *pPatternMsg, PASSTHRU_MSG *pFlowControlMsg,
                                            unsigned long *pFilterID) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl; long st;
    uint32_t have = (pMaskMsg ? 1 : 0) | (pPatternMsg ? 2 : 0) | (pFlowControlMsg ? 4 : 0);
    if (!pFilterID) return ERR_NULL_PARAMETER;
    put32(&b, ChannelID); put32(&b, FilterType); put32(&b, have);
    if (pMaskMsg) put_msg(&b, pMaskMsg);
    if (pPatternMsg) put_msg(&b, pPatternMsg);
    if (pFlowControlMsg) put_msg(&b, pFlowControlMsg);
    lock(); st = call(OP_START_FILTER, &b, &rep, &rl); unlock();
    if (st == STATUS_NOERROR && rl >= 4) *pFilterID = get32(rep);
    free(b.p); free(rep); return st;
}

EXPORT long CALLCONV PassThruStopMsgFilter(unsigned long ChannelID, unsigned long FilterID) {
    return simple(OP_STOP_FILTER, 2, ChannelID, FilterID, 0, 0, NULL);
}

EXPORT long CALLCONV PassThruSetProgrammingVoltage(unsigned long DeviceID, unsigned long PinNumber, unsigned long Voltage) {
    return simple(OP_SET_PROG_V, 3, DeviceID, PinNumber, Voltage, 0, NULL);
}

EXPORT long CALLCONV PassThruReadVersion(unsigned long DeviceID, char *pFirmwareVersion, char *pDllVersion, char *pApiVersion) {
    (void)DeviceID;
    if (!pFirmwareVersion || !pDllVersion || !pApiVersion) return ERR_NULL_PARAMETER;
    strcpy(pFirmwareVersion, "ME7 emulator 1.0");
    strcpy(pDllVersion, "1.0");
    strcpy(pApiVersion, "04.04");
    return STATUS_NOERROR;
}

EXPORT long CALLCONV PassThruGetLastError(char *pErrorDescription) {
    if (!pErrorDescription) return ERR_NULL_PARAMETER;
    strcpy(pErrorDescription, g_err);
    return STATUS_NOERROR;
}

EXPORT long CALLCONV PassThruIoctl(unsigned long ChannelID, unsigned long IoctlID, void *pInput, void *pOutput) {
    buf_t b = { 0 }; unsigned char *rep; size_t rl; long st; unsigned long i, n = 0;
    SCONFIG_LIST *cl = (SCONFIG_LIST *)pInput;
    put32(&b, ChannelID); put32(&b, IoctlID);
    if ((IoctlID == GET_CONFIG || IoctlID == SET_CONFIG)) {
        if (!cl || (cl->NumOfParams && !cl->ConfigPtr)) { free(b.p); return ERR_NULL_PARAMETER; }
        n = cl->NumOfParams;
        put32(&b, n);
        for (i = 0; i < n; ++i) {
            put32(&b, cl->ConfigPtr[i].Parameter);
            if (IoctlID == SET_CONFIG) put32(&b, cl->ConfigPtr[i].Value);
        }
    } else put32(&b, 0);
    if ((IoctlID == READ_VBATT || IoctlID == READ_PROG_VOLTAGE) && !pOutput) { free(b.p); return ERR_NULL_PARAMETER; }
    lock(); st = call(OP_IOCTL, &b, &rep, &rl); unlock();
    if (st == STATUS_NOERROR) {
        if (IoctlID == GET_CONFIG)
            for (i = 0; i < n && 4 * (i + 1) <= rl; ++i) cl->ConfigPtr[i].Value = get32(rep + 4 * i);
        if ((IoctlID == READ_VBATT || IoctlID == READ_PROG_VOLTAGE) && rl >= 4) *(unsigned long *)pOutput = get32(rep);
    }
    free(b.p); free(rep); return st;
}
