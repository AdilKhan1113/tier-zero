---
id: KB-032
title: "VPN setup and sign-in (QuillConnect)"
category: networking
systems: [vpn, quillconnect]
last_reviewed: 2026-09-15
owner_team: Network
audience: employee
---

QuillConnect replaced TunnelGate in June 2026. Key fobs no longer work, and the old gateway is switched off. If you still see a TunnelGate icon, follow **Remove TunnelGate** below.

## Do you need the VPN?
You need it for network drives, LedgerLine and RouteBoard when you're outside an office. You don't need it for email, Teams, OneDrive, SharePoint, PeopleHub or FreightDesk, which all work over the normal internet. In an office you never need it.

## Install QuillConnect
It's already on laptops issued after June 2026. On older laptops:
1. Open **Company Portal** from the Start menu.
2. Search for **QuillConnect** and select **Install**. You don't need the office network or administrator rights.
3. Wait for **Installed** to appear, then restart the laptop.

## Connect
1. Make sure you have a working internet connection. Open any website to check. In a hotel or café, sign in to their Wi-Fi page first.
2. Open **QuillConnect** from the Start menu.
3. Check that the gateway is `vpn.quillhaven.example`. It's filled in for you.
4. Select **Sign in**, and use your work **email address** and normal password.
5. Type the two-digit number shown on screen into Microsoft Authenticator on your phone.
6. Wait for the shield icon near the clock to turn green. It usually takes under 10 seconds.

## If it says authentication failed (QC-401)
The most common causes, in order:
1. Your account is locked, often after several wrong passwords. See [KB-005](KB-005). Reinstalling QuillConnect doesn't help.
2. You changed your password recently and QuillConnect saved the old one. In QuillConnect, select the gear, then **Forget saved sign-in**, and sign in again.
3. You used your staff number. QuillConnect only accepts your email address.
4. The Authenticator prompt timed out. It lasts 60 seconds, so have your phone ready.

Don't keep retrying. After 6 wrong passwords your account locks.

## Remove TunnelGate
1. Open Windows **Settings**, **Apps**, **Installed apps**.
2. Find **TunnelGate**, select the three dots, then **Uninstall**.
3. Restart the laptop.

Running both clients causes error QC-720. Put your old key fob in the recycling box at your local IT desk.

## Working from another country
The VPN blocks sign-ins from outside your home country unless you have travel approval. See [KB-076](KB-076) at least 5 working days before you travel.

## Staying connected
QuillConnect disconnects after 12 hours, or after 60 minutes without activity. Reconnect in the same way. If it drops more often than that, your Wi-Fi is the likely cause: see [KB-036](KB-036) and attach a Diagnose report to your ticket ([KB-043](KB-043)).

---

*Quillhaven Freight is a fictional company. This article is demo data.*
