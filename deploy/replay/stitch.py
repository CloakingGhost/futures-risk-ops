"""리플레이 파일 잇기(U7 M1·M6). export-session.sh 로 내보낸 세션 파일 여러 개를 한 파일로 잇는다.

- 세션 안의 체결 간격과 몰림은 그대로 둔다. 바꾸는 것은 둘뿐이다:
  1. 세션 사이 시간(밤)을 빼고 앞 세션 끝 1초 뒤에 다음 세션을 붙인다(received_ms).
  2. 누적거래량을 세션마다 0부터가 아니라 이어서 센다(acc_volume). 같은 값이 다시 오면 중복 방지 키에 걸려 버려지고,
     값이 거꾸로 가면 누락 감지(④)가 잘못 울린다.
- --until HHMMSS: 그 영업시간(bsop_hour) 이후 체결을 뺀다. 예: 153400 은 종가 단일가(15:35~15:45)의 빈 구간을 뺀다
  (리플레이 캘린더에서는 그 시각이 장중이라 ① 이 잘못 울린다).
- 실제 체결로 만든 파일이라 저장소 안에는 쓰지 않는다(절대 규칙 3): 출력 폴더의 위쪽 어디에 .git 이 있으면 거절한다.

    python deploy/replay/stitch.py --out ../local-data/replay/stitched.csv.gz [--until 153400] A.csv.gz B.csv.gz ...
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import sys
from pathlib import Path

HEADER = ["received_ms", "bsop_hour", "price", "qty", "acc_volume", "open_interest",
          "theoretical_price", "market_basis", "disparity_rate"]
GAP_MS = 1000


def read(path: Path) -> tuple[list[str], list[list[str]]]:
    """(주석 줄, 행). 첫 비주석 줄은 머리글이어야 한다."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        lines = handle.read().splitlines()
    comments = [line for line in lines if line.startswith("#")]
    table = list(csv.reader(line for line in lines if line and not line.startswith("#")))
    if not table or table[0] != HEADER:
        raise ValueError(f"{path.name}: unexpected header")
    rows = table[1:]
    if not rows:
        raise ValueError(f"{path.name}: no rows")
    return comments, rows


def inside_git(folder: Path) -> bool:
    return any((parent / ".git").exists() for parent in (folder, *folder.parents))


def stitch(files: list[Path], until: str | None) -> tuple[list[str], list[list[str]]]:
    out: list[list[str]] = []
    symbol = None
    last_ms = last_acc = None
    for path in files:
        comments, rows = read(path)
        if symbol is None:
            symbol = next((c.split("=", 1)[1] for c in comments if c.startswith("# symbol=")), None)
        if until:
            rows = [r for r in rows if r[1] < until]
            if not rows:
                raise ValueError(f"{path.name}: no rows before {until}")
        first_ms, first_acc, first_qty = int(rows[0][0]), int(rows[0][4]), int(rows[0][3])
        shift_ms = 0 if last_ms is None else last_ms + GAP_MS - first_ms
        shift_acc = 0 if last_acc is None else last_acc - first_acc + first_qty
        previous = None
        for row in rows:
            ms = int(row[0]) + shift_ms
            if previous is not None and ms < previous:
                raise ValueError(f"{path.name}: received_ms goes backwards")
            previous = ms
            out.append([str(ms), row[1], row[2], row[3], str(int(row[4]) + shift_acc), *row[5:]])
        last_ms, last_acc = int(out[-1][0]), int(out[-1][4])
    head = [f"# symbol={symbol or ''}",
            f"# stitched from {len(files)} real exports ({', '.join(p.name for p in files)}): "
            "session gaps removed, acc_volume continued. Real market data: keep outside the repository."]
    return head, out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Join exported replay sessions into one file.")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--until", help="drop trades at or after this bsop_hour (HHMMSS)")
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    if args.until and not (len(args.until) == 6 and args.until.isdigit()):
        parser.error("--until must be HHMMSS")
    if not args.out.name.endswith(".csv.gz"):
        parser.error("--out must end with .csv.gz")
    folder = args.out.resolve().parent
    if not folder.is_dir():
        parser.error(f"folder does not exist: {folder}")
    if inside_git(folder):
        print(f"error: refusing to write real trades inside a git repository (rule 3): {args.out}", file=sys.stderr)
        return 3
    try:
        head, rows = stitch(args.files, args.until)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    buffer = io.StringIO()
    buffer.write("\n".join(head) + "\n")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    tmp = args.out.with_name(args.out.name + ".part")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="") as handle:
        handle.write(buffer.getvalue())
    tmp.replace(args.out)
    hours = (int(rows[-1][0]) - int(rows[0][0])) / 3_600_000
    print(f"stitched {len(rows)} rows from {len(args.files)} files ({hours:.1f} h at x1) to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
