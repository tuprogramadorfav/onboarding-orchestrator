"""Keeps the documents table up to date, outside of any request.

python -m app.update_documents propose policy.txt proposal.json   (LLM proposes, code checks)
python -m app.update_documents approve proposal.json              (a person reviews and approves)
"""

import argparse
import asyncio
from pathlib import Path

from pydantic import BaseModel

from app import claude_demo, guardrails
from app.documents import TABLE_PATH, Change, apply_changes, load_table
from app.privacy import hide_numbers


class ProposalFile(BaseModel):
    base_version: int
    changes: list[Change]


def show(changes: list[Change]) -> None:
    for change in changes:
        sign = "+" if change.action == "add" else "-"
        print(f'{sign} {change.table}.{change.row}: {change.document}  ({change.reason})\n    policy: "{change.quote}"')


def propose(policy: Path, output: Path) -> None:
    table = load_table()
    text = hide_numbers(policy.read_text())
    changes = asyncio.run(claude_demo.propose_table_changes(table, text))
    if not changes:
        print("No changes needed.")
        return
    show(changes)
    guardrails.check_quotes(changes, text)
    apply_changes(table, changes)  # raises if any change is not allowed
    output.write_text(ProposalFile(base_version=table.version, changes=changes).model_dump_json(indent=2))
    print(f"Checks passed. Nothing has changed yet: a person must approve {output}")


def approve(proposal_path: Path, table_path: Path = TABLE_PATH) -> None:
    proposal = ProposalFile.model_validate_json(proposal_path.read_text())
    table = load_table(table_path)
    if proposal.base_version != table.version:
        raise ValueError(f"proposal is for version {proposal.base_version}, the table is at {table.version}")
    new = apply_changes(table, proposal.changes)
    show(proposal.changes)
    if input(f"Publish version {new.version}? Type 'approve': ").strip() != "approve":
        print("Not approved. Nothing changed.")
        return
    temporary = table_path.with_suffix(".tmp")
    temporary.write_text(new.model_dump_json(indent=2) + "\n")
    temporary.replace(table_path)  # atomic, so a running request never reads half a file
    print(f"Published version {new.version}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("propose")
    command.add_argument("policy", type=Path)
    command.add_argument("output", type=Path)
    commands.add_parser("approve").add_argument("proposal", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "propose":
            propose(args.policy, args.output)
        else:
            approve(args.proposal)
    except (ValueError, RuntimeError) as error:
        parser.exit(1, f"Rejected: {error}\n")


if __name__ == "__main__":
    main()
