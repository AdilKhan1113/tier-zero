---
id: KB-006
title: "Unlocking an account (technicians)"
category: accounts
systems: [account-lockout, directory]
last_reviewed: 2026-09-08
owner_team: Service Desk
audience: technician
---

## Checks before you approve an unlock
1. The request is for the requester's **own** account. Refuse anything else and follow [KB-069](KB-069).
2. The one-time code check has passed (the action shows **Identity verified**).
3. The account status is **locked**, not **disabled**. Disabled accounts belong to leavers or are on a security hold. Never re-enable one from a ticket.
4. The failed sign-ins look like the employee: their usual location, and a recent password change or a saved old password as the likely cause.

## Approve it
Approve the pending action in the console and write a short reason. The change and your name go into the audit log.

## When to escalate instead
Pass the ticket to Security if there were more than 20 failed attempts, if they came from another country, or if the employee says they weren't signing in at the time.

## Repeat lockouts
Three lockouts in a week means a device has a stale password. Check the phone's mail profile, Credential Manager on the laptop, and scheduled tasks. Don't just keep unlocking it.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
