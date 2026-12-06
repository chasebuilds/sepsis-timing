"""Command line: demo, check, report, policy, rules."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from sepsis_timing import __version__
from sepsis_timing.analysis import Analysis, analyze
from sepsis_timing.demo import write_demo
from sepsis_timing.html_report import to_html
from sepsis_timing.loader import InputError, load
from sepsis_timing.policy import POLICY_TOML, PolicyError, load_policy
from sepsis_timing.reports import issues_csv, to_json, to_text
from sepsis_timing.rules import RULES
from sepsis_timing.timeparse import ParseError, parse_timestamp


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sepsis-timing", description=__doc__)
    p.add_argument("--version", action="version", version=f"sepsis-timing {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("encounters", help="an encounters CSV file")
        sp.add_argument("events", help="an events CSV file (long format)")
        sp.add_argument("--policy", help="policy TOML (default: the built-in example policy)")
        sp.add_argument("--as-of", help="timestamps after this moment are future (SP007)")
        sp.add_argument("-o", "--output", help="write to this file instead of stdout")

    d = sub.add_parser("demo", help="write the synthetic inputs and every output")
    d.add_argument("folder")
    d.add_argument("--inputs-only", action="store_true")
    c = sub.add_parser("check", help="list findings as CSV, exit 1 if any error")
    common(c)
    c.add_argument("--rule", help="only this rule, such as SP004")
    r = sub.add_parser("report", help="the full report")
    common(r)
    r.add_argument("--format", choices=["text", "json", "html"], default="text")
    po = sub.add_parser("policy", help="print the built-in example policy")
    po.add_argument("-o", "--output")
    sub.add_parser("rules", help="list the data-quality rules")
    return p


def _emit(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)


def _analysis(args: argparse.Namespace) -> Analysis:
    policy = load_policy(args.policy)
    if args.as_of:
        try:
            when = parse_timestamp(args.as_of)
        except ParseError as e:
            raise PolicyError(f"--as-of: {e}") from e
        policy = replace(policy, as_of=when)
    return analyze(load(args.encounters, args.events, policy), policy)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "demo":
            files = write_demo(args.folder, args.inputs_only)
            print(f"wrote {len(files)} files under {args.folder}")
            return 0
        if args.cmd == "policy":
            _emit(POLICY_TOML, args.output)
            return 0
        if args.cmd == "rules":
            for r in RULES.values():
                print(f"{r.id}  {r.severity:<8} {r.title}")
            return 0
        if args.cmd == "check" and args.rule and args.rule.upper() not in RULES:
            print(f"error: unknown rule {args.rule}", file=sys.stderr)
            return 2
        an = _analysis(args)
        if args.cmd == "check":
            if args.rule:
                an.issues[:] = [i for i in an.issues if i.rule == args.rule.upper()]
            _emit(issues_csv(an), args.output)
            return 1 if any(i.severity == "error" for i in an.issues) else 0
        fmt = args.format
        _emit(to_html(an) if fmt == "html" else to_json(an) if fmt == "json" else to_text(an),
              args.output)
        return 0
    except (InputError, PolicyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
