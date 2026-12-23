"""Run checks from live ACP reports and inspect recorded revisions independently."""

import os
import re

from aiohttp import web

import files
import git_review
import worktrees
from ade.agents import MAX_REVIEWERS, Rejected, action_digest
from ade.hc import HcClient
from ade.terminals import ID


def valid(run, cwd, review):
    if not isinstance(review, dict) or review.keys() != {
        "source",
        "base",
        "head",
        "turn",
        "reports",
        "create",
    }:
        return False
    source, base, head = (review[k] for k in ("source", "base", "head"))
    reports = review["reports"]
    return (
        isinstance(run, str)
        and ID.fullmatch(run)
        and all(
            isinstance(path, str)
            and os.path.isabs(path)
            and path.isprintable()
            and len(path.encode()) <= 4095
            for path in (source, cwd)
        )
        and all(
            isinstance(commit, str) and git_review.COMMIT.fullmatch(commit)
            for commit in (base, head)
        )
        and base != head
        and len(base) == len(head)
        and type(review["turn"]) is int
        and review["turn"] >= 0
        and isinstance(reports, list)
        and 1 <= len(reports) <= MAX_REVIEWERS
        and all(isinstance(r, str) and re.fullmatch("[0-9a-f]{32}", r) for r in reports)
        and len(set(reports)) == len(reports)
        and type(review["create"]) is bool
        and (
            not review["create"]
            or cwd == source + "-check-" + run.replace("-", "")[:12]
        )
    )


def install(app, agents, terminals):
    async def dispatch(request):
        try:
            data = await request.json()
            operation = data.pop("action")
            argv = data.pop("argv") if operation == "run" else None
            if operation not in (
                "run",
                "lookup",
                "inspect",
                "inspect_record",
            ) or data.keys() != {
                "run",
                "agent",
                "cwd",
                "review",
            }:
                raise ValueError
            run, aid, cwd, review = (data[k] for k in ("run", "agent", "cwd", "review"))
            if not (
                isinstance(aid, str) and ID.fullmatch(aid) and valid(run, cwd, review)
            ):
                raise ValueError
            if operation == "run" and not (
                isinstance(argv, list)
                and argv
                and all(isinstance(s, str) and "\0" not in s for s in argv)
            ):
                raise ValueError
        except (AttributeError, KeyError, ValueError, TypeError, RecursionError):
            raise web.HTTPBadRequest() from None

        # A lost receipt can be queried after a restart without retaining or
        # resending the command. The terminal also hashes the original argv.
        key = "review-check-" + action_digest(data).hex()
        files.require_authorized(request)
        if operation == "lookup":
            async with HcClient(terminals.socket) as hc:
                rows = await terminals.rows(hc)
            files.require_authorized(request)
            return web.json_response(
                {"run": run, "terminal": terminals.receipt(key, rows)}
            )

        scope = {k: review[k] for k in ("source", "base", "head")}
        if operation == "inspect_record":
            # No command, terminal or live report is necessary to read two
            # existing commits. This observation cannot authorize a launch.
            result = await worktrees.inspect_record(**scope, cwd=cwd)
            files.require_authorized(request)
            return web.json_response({"run": run, **result})

        def authorize():
            files.require_authorized(request)
            try:
                lead = agents.lookup(aid)
                lead.require_turn(review["turn"])
                reports = lead.selected_reports(review["reports"])
            except Rejected:
                raise web.HTTPConflict(reason="review_stale") from None
            if (
                agents.closed
                or lead.state != "idle"
                or lead.incoming
                or lead.outgoing
                or not lead.matches_review(reports, scope)
            ):
                raise web.HTTPConflict(reason="review_stale")
            if not lead.client.directory.current():
                raise web.HTTPConflict(reason="review_missing")

        authorize()
        try:
            if operation == "inspect":
                if review["create"]:
                    raise web.HTTPBadRequest()
                await worktrees.check_checkout(**scope, cwd=cwd)
                authorize()
                return web.json_response(
                    {"run": run, "cwd": cwd, "head": review["head"]}
                )
            # Slow checkout creation must not monopolize the terminal lock.
            async with HcClient(terminals.socket) as hc:
                rows = await terminals.rows(hc)
                if review["create"]:
                    await worktrees.prepare_checkout(
                        **scope, cwd=cwd, authorize=authorize
                    )
                else:
                    await worktrees.check_checkout(**scope, cwd=cwd)
                authorize()
                command = {
                    "key": key,
                    "cwd": cwd,
                    "argv": argv,
                    "label": "check-" + run[:8],
                }
                # No await between the last check and the SQLite reservation.
                # A duplicate is reconciled by key, never by directory or name.
                row = await terminals.create(hc, rows, command)
        except worktrees.ReviewError as exc:
            raise web.HTTPConflict(reason=str(exc)) from None
        return web.json_response({"run": run, "terminal": row})

    # Older hosts ignore extra create options. Require a separate operation.
    app.router.add_post("/v1/review-checks", dispatch)
