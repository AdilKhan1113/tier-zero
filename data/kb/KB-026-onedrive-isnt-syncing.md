---
id: KB-026
title: "OneDrive isn't syncing"
category: m365
systems: [onedrive]
last_reviewed: 2026-06-24
owner_team: Service Desk
audience: employee
---

Look at the OneDrive cloud icon near the clock.

| Icon | Meaning | Fix |
|---|---|---|
| Blue arrows | Syncing | Wait. Large uploads take time. |
| Grey cloud with a line | Signed out | Click it and sign in with your work account. |
| Red cross | An error | Click it to see which file is the problem. |
| Paused | Sync is paused | Click it, then **Resume syncing**. |

## Fix file errors
OneDrive can't sync files with these characters in the name: `" * : < > ? / \ |`. Paths longer than 400 characters also fail. Rename the file or move it to a shorter folder.

## Reset OneDrive
If it's stuck on "Processing changes" for more than an hour:
1. Press **Windows + R**.
2. Type `%localappdata%\Microsoft\OneDrive\onedrive.exe /reset` and press Enter.
3. Wait 2 minutes. If the cloud icon doesn't come back, open OneDrive from the Start menu.

A reset doesn't delete your files. OneDrive checks everything again, which can take a few hours.

## Out of space
You have 1 TB. If your laptop's disk is full instead, right-click large folders and choose **Free up space**: the files stay in the cloud.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
