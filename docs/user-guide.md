# User guide

How to run a pentest with Blindspot, from signing in to handing over a report. Installing and looking after it is in the [administrator guide](admin-guide.md).

> **Only test what you own or have written permission to test.** Blindspot sends real attacks. Read the [terms of use](../DISCLAIMER.md) and [acceptable use](../ACCEPTABLE_USE.md) pages.

There are two roles. An **administrator** can do everything below. A **viewer** can read all of it and change only their own account.

## 1. Sign in

Sign in with your password or a passkey, and accept the terms of use the first time. See [Accounts and sign-in](how-to/accounts.md) and [the app shell](how-to/app-shell.md) for the menu and the command palette.

## 2. Make a pentest

**Pentests** → **New pentest**. Give it a name, choose the methodology and the box (black, grey or white), and write the scope one entry per line. Out of scope always wins. Set the rules: how intrusive a test may be, the request rate and the testing window. See [Pentests](how-to/pentests.md#scope).

For a white-box pentest, import the code on the pentest's page ([Source code](how-to/source-code.md)). Add test accounts if the target needs signing in.

## 3. Authorize it

**Confirm permission**, read the statement and type the pentest's name to agree. Keep the signed letter from the target's owner with it. Then **Start**.

## 4. Deploy the agents

On the pentest, **Agents** → **Deploy agents**. Pick a preset (passive recon only, safe full assessment or deep dive), or choose categories and tests, look at what would happen and confirm. An AI model must be set up first ([AI providers](how-to/ai-providers.md)).

## 5. Follow the mission

**Mission control** shows the plan, every tool call, the spend against the caps and what is waiting for you. Approve or deny the steps that need a person, and approve each finished category before the mission goes on. **Pause**, **Cancel** and the **kill switch** stop things at once. See [Mission control](how-to/mission-control.md) and [Agents and missions](how-to/agents.md).

## 6. Read the results

**Results** holds what every tool returned, in a friendly, a technical and a raw view. You can also import the output of your own tools. See [Results](how-to/results.md).

## 7. Work the findings

**Findings** is what your team stands behind: rated with CVSS, with evidence, a status and a history. Make findings from a result, verify them, merge duplicates, ask for a retest after a fix. CVEs are looked up with their known exploitation and probability. See [Findings](how-to/findings.md) and [CVE enrichment](how-to/cves.md).

## 8. Write the report

**Reports** → **Write a report**, write the summary, generate a version and download it as PDF, HTML, Markdown or JSON. See [Reports](how-to/reports.md).

## Ask the assistant

The chat panel answers questions about your pentests from what Blindspot holds, cites where each answer came from, and can offer actions that you confirm. See [The chat](how-to/chat.md).

## See where things stand

The [overview](how-to/dashboard.md) shows open findings, coverage, missions, approvals, AI spend and problems. [AI usage](how-to/usage.md) breaks the spend down, and the [agent reference](reference/agents.md) lists what every agent is told and may use.
