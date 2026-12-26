"""Run selected checks without using configured execution hosts."""

import argparse
import asyncio
import os
import shutil
import sys

# These modules own their fixtures. Only the listed cases may be forwarded
# to them. Desktop and mobile run on the same two disposable daemons.
TOOLS = (
    "workspaces",
    "sync",
    "idle",
    "tabs",
    "navigation",
    "paths",
    "links",
    "ghostty",
    "drafts",
    "sessions",
    "notifications",
)
ADE = ("tasks", "launch", "review")
ARRANGE = ("drag", "keyboard", "transfer", "move", "overflow", "phone-layout")
DESKTOP = ("cursor", "clipboard", "dock", "restore")
MOBILE = ("keys", "overview", "reply", "resize")
CROSS_HOST = ("collaboration", "verification")
PAIR = (*DESKTOP, *MOBILE, *CROSS_HOST)
CASES = {"ade_e2e": ADE, "tools_e2e": TOOLS, "arrange_e2e": ARRANGE, "isolated": PAIR}
STANDALONE = {
    "host": "ade_host_e2e",
    "pane-start": "pane_start_e2e",
    "stall": "terminal_recovery_e2e",
    "terminal-journey": "terminal_journey_e2e",
    "reflow": "terminal_reflow_e2e",
    "terminal-missing": "terminal_missing_e2e",
    "host-return": "host_return_e2e",
    "parallel-input": "parallel_input_e2e",
    "details-target": "details_target_e2e",
    "inspector": "inspector_e2e",
    "file-finder": "file_finder_e2e",
    "inline-comments": "inline_comments_e2e",
    "review-passage": "review_passage_e2e",
    "pane-identity": "pane_identity_e2e",
    "pane-return": "pane_return_e2e",
    "pane-history": "pane_history_e2e",
    "tab-preview": "tab_preview_e2e",
    "prompts": "terminal_history_e2e",
    "program-records": "program_records_e2e",
    "pairing": "pairing_e2e",
    "agents": "agents_e2e",
    "prompt-receipt": "prompt_receipt_e2e",
    "permission-peek": "permission_peek_e2e",
    "reports": "reports_e2e",
    "parallel-reports": "parallel_reports_e2e",
    "fixed-review": "fixed_review_e2e",
    "review-updates": "review_updates_e2e",
    "report-locations": "report_locations_e2e",
    "review-checks": "review_checks_e2e",
    "review-record": "review_record_e2e",
    "review-issue": "review_issue_e2e",
    "report-handoff": "report_handoff_e2e",
    "quote-return": "quote_return_e2e",
    "task-agent": "task_agent_e2e",
    "task-focus": "task_focus_e2e",
    "task-references": "task_references_e2e",
    "reference-reader": "reference_reader_e2e",
    "check-peek": "check_peek_e2e",
    "attention": "attention_e2e",
    "agent-recovery": "agent_recovery_e2e",
    "agent-draft-recovery": "agent_draft_recovery_e2e",
    "resources": "resources_e2e",
    "tree-preview": "tree_preview_e2e",
    "commit-pane": "commit_pane_e2e",
    "targets": "ade_targets_e2e",
    "input": "terminal_input_e2e",
    "appearance": "appearance_e2e",
    "files": "file_e2e",
    "write": "write_e2e",
    "password": "password_e2e",
    "sequence": "e2e",
    "display": "display_e2e",
    "image": "image_e2e",
    "motion": "motion_e2e",
    "rendering": "rendering_e2e",
    "tui": "tui_e2e",
}
GROUPS = {
    "independent": (
        "host",
        "pane-start",
        "stall",
        "terminal-journey",
        "reflow",
        "terminal-missing",
        "host-return",
        "parallel-input",
        "details-target",
        "inspector",
        "file-finder",
        "inline-comments",
        "review-passage",
        "pane-identity",
        "pane-return",
        "pane-history",
        "tab-preview",
        "prompts",
        "program-records",
        "pairing",
        "agents",
        "prompt-receipt",
        "permission-peek",
        "reports",
        "parallel-reports",
        "fixed-review",
        "review-updates",
        "report-locations",
        "review-checks",
        "review-record",
        "review-issue",
        "report-handoff",
        "quote-return",
        "task-agent",
        "task-focus",
        "task-references",
        "reference-reader",
        "check-peek",
        "attention",
        "agent-recovery",
        "agent-draft-recovery",
        "resources",
        "tree-preview",
        "commit-pane",
        "targets",
    ),
    "ade": (*ADE, *CROSS_HOST),
    "tools": TOOLS,
    "reconnect": ("stall", "host-return"),
    "arrange": ARRANGE,
    "desktop": DESKTOP,
    "mobile": (*MOBILE, "phone-layout"),
}


def scenarios(names, parser=None):
    """Keep the existing direct module commands running every case by default."""
    parser = parser or argparse.ArgumentParser()
    parser.add_argument("cases", nargs="*", choices=names)
    args = parser.parse_args()
    args.cases = args.cases or names
    return args


def plan(names):
    selected = {case for name in names for case in GROUPS.get(name, (name,))}
    for name, module in STANDALONE.items():
        if name in selected:
            yield module, ()
    for module, cases in CASES.items():
        subset = tuple(case for case in cases if case in selected)
        if subset:
            yield module, subset


async def check(name, cases=()):
    from tests.ui import browser_env

    env = browser_env()
    print(f"\nRunning tests.{name}", *cases, flush=True)
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-u", "-m", "tests." + name, *cases, env=env
    )
    try:
        status = await proc.wait()
    finally:
        if proc.returncode is None:
            proc.terminate()
            await proc.wait()
    if status:
        raise SystemExit(f"tests.{name} failed with exit code {status}")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    names = [
        *STANDALONE,
        *(case for cases in CASES.values() for case in cases),
    ]
    parser.add_argument("--only", nargs="*", choices=[*names, *GROUPS], metavar="CHECK")
    only = parser.parse_args().only
    if only == []:
        print("Run one or more checks with 'mise run check tabs reply'.")
        print("Each group name also runs all checks on its line.\n")
        for group, cases in GROUPS.items():
            print(f"{group:10} {' '.join(cases)}")
        print(f"\nOther checks    {' '.join(STANDALONE)}")
        return
    selected = only or names
    if not (os.getenv("HC_TEST_BIN") or shutil.which("ade-hc") or shutil.which("hc")):
        parser.error("install the test core or set HC_TEST_BIN first")
    if "tui" in selected and not (shutil.which("vi") and shutil.which("tmux")):
        if only:
            parser.error("tui requires vi and tmux")
        selected.remove("tui")
        print(
            "Skipping optional Vim and tmux checks. Both vi and tmux are required.",
            flush=True,
        )
    modules = list(plan(selected))
    for name, cases in modules:
        await check(name, cases)
    if only:
        print("\nPassed", *dict.fromkeys(only))
    else:
        print(f"\n{len(modules)} local browser and protocol checks passed.")


if __name__ == "__main__":
    asyncio.run(main())
