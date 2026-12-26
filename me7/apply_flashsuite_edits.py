"""Apply Flash Suite's 28 core edits (message 8, section 9) to c167core.c.

Usage (from D:\\Foundation\\emulators\\me7):
    python apply_flashsuite_edits.py "FlashSuite_to_Antler_-_message_8.md" c167core.c [--dry-run]

- Checks the base file's MD5 against the one Flash Suite named (32f26c03...).
  If it differs, it stops: our core has moved on, and the edits were made for that exact copy.
- Applies the edits in order. Each anchor is searched from where the previous edit landed;
  if it isn't found there, the whole file is searched and it must occur exactly once.
- Writes c167core.c.before_flashsuite (backup) and the edited c167core.c.
- Nothing is written with --dry-run or if any edit fails.
"""
import hashlib, re, sys, shutil

BASE_MD5 = "32f26c03b09a46c8ccc5cd896360c573"


def parse(md):
    sec = md.split("## 9.", 1)[1]
    parts = re.split(r"\*\*Change (\d+)\.\*\* ", sec)[1:]
    edits = []
    for i in range(0, len(parts), 2):
        n, body = int(parts[i]), parts[i + 1]
        blocks = re.findall(r"```c\n(.*?)```", body, re.S)
        kind = "after" if body.startswith("After") else "replace" if body.startswith("Replace") else None
        if kind is None or len(blocks) != 2:
            raise SystemExit(f"Change {n}: cannot parse ({kind}, {len(blocks)} code blocks)")
        edits.append((n, kind, blocks[0], blocks[1]))
    return edits


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    force = "--force" in sys.argv
    if len(args) != 2:
        raise SystemExit(__doc__)
    md = open(args[0], encoding="utf-8").read().replace("\r\n", "\n")
    raw = open(args[1], "rb").read()
    md5 = hashlib.md5(raw).hexdigest()
    print(f"base {args[1]}: {len(raw)} bytes, MD5 {md5}")
    if md5 != BASE_MD5 and not force:
        raise SystemExit(f"MD5 is not the one Flash Suite edited ({BASE_MD5}). Stopping (use --force to try anyway).")
    crlf = b"\r\n" in raw
    src = raw.decode("latin-1").replace("\r\n", "\n")
    edits = parse(md)
    print(f"{len(edits)} edits parsed")
    if [e[0] for e in edits] != list(range(1, len(edits) + 1)):
        raise SystemExit("edits are not numbered 1..N in order")
    cur, failed = 0, []
    for n, kind, anchor, new in edits:
        pos = src.find(anchor, cur)
        how = "forward"
        if pos < 0:
            if src.count(anchor) != 1:
                failed.append(f"Change {n}: anchor found {src.count(anchor)} times")
                continue
            pos, how = src.find(anchor), "whole file"
        if kind == "after":
            at = pos + len(anchor)
            src = src[:at] + new + src[at:]
            cur = at + len(new)
        else:
            src = src[:pos] + new + src[pos + len(anchor):]
            cur = pos + len(new)
        print(f"  Change {n:2d} {kind:7s} ok ({how})")
    if failed:
        print("\n".join(failed))
        raise SystemExit("not written: some edits failed")
    out = src.replace("\n", "\r\n") if crlf else src
    out = out.encode("latin-1")
    print(f"result: {len(out)} bytes, MD5 {hashlib.md5(out).hexdigest()}")
    if dry:
        print("dry run: nothing written")
        return
    shutil.copyfile(args[1], args[1] + ".before_flashsuite")
    open(args[1], "wb").write(out)
    print(f"written; backup at {args[1]}.before_flashsuite. Next: build_core.bat, then the regression.")


if __name__ == "__main__":
    main()
