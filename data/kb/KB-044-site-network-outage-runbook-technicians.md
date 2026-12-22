---
id: KB-044
title: "Site network outage runbook (technicians)"
category: networking
systems: [outage, wan]
last_reviewed: 2026-07-28
owner_team: Network
audience: technician
---

Use this when several people in one office lose the network at the same time.

## Confirm the scope (5 minutes)
1. Check the status board for the office's two internet lines and the core switch.
2. Call the office's front desk on its mobile, not its desk phone.
3. Ask which of these fail: Wi-Fi, wired, both, or only certain systems.

## Raise it as P1
1. Set the ticket to P1 and link every related ticket to it.
2. Call the on-call network engineer on extension 4999.
3. Post on the status page within 15 minutes: what's affected, since when, and when the next update is due.

## First actions
1. If only one internet line is down, check that traffic has moved to the other one. This should happen by itself within 60 seconds.
2. If both lines are down, call the provider. Contract numbers are in the KeyHarbour vault called **NOC**.
3. If the core switch is unreachable but the lines are up, send someone on site to check its power. Don't reboot it remotely.
4. If only Wi-Fi is down, restart the wireless controller for that office, not the access points one by one.

## Keep the warehouse moving
Handheld scanners store up to 4 hours of scans. Tell the shift manager to keep scanning and not to restart the devices, because a restart deletes unsent scans.

## Close it
1. Confirm with the front desk and one person in each department.
2. Update the status page.
3. Write the incident review within 2 working days.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
