// Linux stand-ins for the Windows bits of Antler's J2534 wrapper (test harness only).
#pragma once
#ifdef __cplusplus
#include <cstdint>
#include <cstring>
#include <string>
#include <map>
#include <memory>
#include <tuple>
#endif
#ifndef _WIN32
#include <dlfcn.h>
typedef void* HINSTANCE;
#define CALLBACK
typedef long (CALLBACK* PTOPEN)(void *, unsigned long *);
typedef long (CALLBACK* PTCLOSE)(unsigned long);
typedef long (CALLBACK* PTCONNECT)(unsigned long, unsigned long, unsigned long, unsigned long, unsigned long *);
typedef long (CALLBACK* PTDISCONNECT)(unsigned long);
typedef long (CALLBACK* PTREADMSGS)(unsigned long, void *, unsigned long *, unsigned long);
typedef long (CALLBACK* PTWRITEMSGS)(unsigned long, void *, unsigned long *, unsigned long);
typedef long (CALLBACK* PTSTARTPERIODICMSG)(unsigned long, void *, unsigned long *, unsigned long);
typedef long (CALLBACK* PTSTOPPERIODICMSG)(unsigned long, unsigned long);
typedef long (CALLBACK* PTSTARTMSGFILTER)(unsigned long, unsigned long, void *, void *, void *, unsigned long *);
typedef long (CALLBACK* PTSTOPMSGFILTER)(unsigned long, unsigned long);
typedef long (CALLBACK* PTSETPROGRAMMINGVOLTAGE)(unsigned long, unsigned long, unsigned long);
typedef long (CALLBACK* PTREADVERSION)(unsigned long, char *, char *, char *);
typedef long (CALLBACK* PTGETLASTERROR)(char *);
typedef long (CALLBACK* PTIOCTL)(unsigned long, unsigned long, void *, void *);
static inline HINSTANCE LoadLibraryA(const char* p) { return dlopen(p, RTLD_NOW); }
static inline void* GetProcAddress(HINSTANCE h, const char* n) { return dlsym(h, n); }
static inline void FreeLibrary(HINSTANCE h) { if (h) dlclose(h); }
#endif
