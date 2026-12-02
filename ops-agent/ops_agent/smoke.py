"""실서버 확인(손으로만). 질문 6개를 부르고 지표 값 없이 시리즈 수·기록 비율·상태 구간만 출력한다.

    uv run --frozen python -m ops_agent.smoke [--minutes 360] [--end 2026-12-02T00:00:00+09:00]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter

from ops_agent import common, kube, prometheus


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the six metric questions against the live cluster.")
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--end", default=None)
    args = parser.parse_args(argv)

    failures = 0
    for name in prometheus.templates():
        try:
            result = prometheus.query(name, args.minutes, args.end)
        except (common.InputError, kube.KubectlError) as error:
            failures += 1
            sys.stdout.write(f"FAIL  {name}: {error}\n")
            continue
        data, coverage = result["data"], result["coverage"]
        statuses = Counter(row[1] for row in data["rows"])
        sys.stdout.write(
            f"OK    {name}: columns={len(data['columns']) - 2} rows={len(data['rows'])} "
            f"recorded={coverage['recorded_points']}/{coverage['expected_points']} "
            f"statuses={dict(statuses)} no_series={data['no_series']}\n"
        )
        for gap in coverage["no_record"]:
            sys.stdout.write(f"      no_record {gap['from']} ~ {gap['to']}\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
