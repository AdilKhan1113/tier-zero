---
id: KB-038
title: "Some websites won't open: DNS problems"
category: networking
systems: [dns]
last_reviewed: 2026-01-09
owner_team: Network
audience: employee
---

DNS turns names such as example.com into addresses. When it fails, some or all sites show **DNS_PROBE_FINISHED_NXDOMAIN** or **Server not found**, while Teams may still work.

1. Try another site. If only one site fails, that site is probably down or blocked, so stop here and raise a ticket with its address.
2. Disconnect and reconnect the VPN, if you're using it.
3. Clear the DNS cache: open **Command Prompt** from the Start menu, type `ipconfig /flushdns` and press Enter.
4. Close every browser window and open the browser again.
5. Restart the laptop.

If it still fails, run Diagnose ([KB-043](KB-043)) and attach the report. Don't change the DNS servers by hand. Internal systems stop working if you do.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
