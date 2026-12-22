"""The code half of verification, and the letters that code writes."""

from __future__ import annotations

import pytest

from tests.fakes import fact, say, step
from tierzero.agent.compose import render
from tierzero.agent.nodes.verify import check_block
from tierzero.agent.state import Block, Evidence

ITEMS = {
    "KB-032 §2": Evidence(
        ref="KB-032 §2",
        title="VPN",
        text="Open **QuillConnect**. The gateway is `vpn.quillhaven.example`. It locks after 6 wrong passwords. "
        "Wait 10 seconds.",
    ),
    "DIRECTORY": Evidence(
        ref="DIRECTORY", title="Account", text="The account is locked after 7 wrong passwords."
    ),
}


@pytest.mark.parametrize(
    "block",
    [
        fact("It locks after six wrong passwords.", "KB-032 §2"),
        step("Open **QuillConnect** and check the gateway `vpn.quillhaven.example`.", "KB-032 §2"),
        fact("Your account was locked after 7 wrong passwords.", "DIRECTORY"),
        say("Sorry about that. Which laptop is it?"),
    ],
)
def test_supported_sentences_pass(block: Block) -> None:
    assert check_block(block, ITEMS) == ""


@pytest.mark.parametrize(
    ("block", "reason"),
    [
        (fact("It locks after 5 wrong passwords.", "KB-032 §2"), "doesn't mention 5"),
        (step("Open **TunnelGate**.", "KB-032 §2"), "TunnelGate"),
        (step("Go to vpn.evil.example.", "KB-032 §2"), "vpn.evil.example"),
        (step("Run `ipconfig /release`.", "KB-032 §2"), "ipconfig"),
        (fact("The VPN is fine.", "KB-099 §1"), "wasn't found for this ticket"),
        (fact("The VPN is fine."), "has no source"),
        (say("Restart it 3 times."), "without a source"),
        (say("Go to https://example.org now."), "without a source"),
        (Block(kind="say", text="Hello.", cites=["KB-032 §2"]), "can't cite"),
        (fact("I've unlocked your account.", "DIRECTORY"), "a change was made"),
        (say("Your account has been unlocked."), "a change was made"),
        (say("We have now reset it."), "a change was made"),
    ],
)
def test_unsupported_sentences_are_caught(block: Block, reason: str) -> None:
    assert reason in check_block(block, ITEMS)


def test_rendering_numbers_steps_and_lists_questions() -> None:
    text = render(
        [
            say("Sorry about that."),
            fact("It is old.", "KB-001 §1", "DIRECTORY"),
            step("One.", "KB-001 §1"),
            step("Two.", "KB-001 §2"),
            say("Which laptop?"),
            say("Which office?"),
        ]
    )
    assert text == (
        "Sorry about that. It is old. [KB-001 §1]\n\n"
        "1. One. [KB-001 §1]\n2. Two. [KB-001 §2]\n\n"
        "- Which laptop?\n- Which office?"
    )
