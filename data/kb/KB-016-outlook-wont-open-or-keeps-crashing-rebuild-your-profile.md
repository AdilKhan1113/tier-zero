---
id: KB-016
title: "Outlook won't open or keeps crashing: rebuild your profile"
category: m365
systems: [outlook]
last_reviewed: 2026-06-10
owner_team: Service Desk
audience: employee
---

Try these in order. Most problems are fixed by step 2.

## Quick checks
1. Restart the laptop.
2. Start Outlook in safe mode: press **Windows + R**, type `outlook.exe /safe` and press Enter.

If Outlook opens in safe mode, an add-in is the problem. Select **File**, **Options**, **Add-ins**, then **Go**, and untick everything except **Teams Meeting Add-in**. Restart Outlook normally.

## Rebuild the profile
Your mail is stored on the server, so you don't lose anything.
1. Close Outlook.
2. Open **Control Panel** and search for **Mail**. Open **Mail (Microsoft Outlook)**.
3. Select **Show Profiles**, then **Add**, and name the new profile `Work`.
4. Enter your work email address and follow the prompts.
5. Under **Always use this profile**, choose `Work`, then select **OK**.
6. Open Outlook. The first sync can take up to an hour for a large mailbox.

## Things to set again
Signatures are kept. You need to turn cached shared calendars and any mail rules marked "client-only" back on.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
