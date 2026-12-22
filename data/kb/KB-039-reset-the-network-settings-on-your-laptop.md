---
id: KB-039
title: "Reset the network settings on your laptop"
category: networking
systems: [dns, wifi, ip]
last_reviewed: 2025-08-18
owner_team: Network
audience: employee
---

Do this if you've tried the normal fixes and still have no connection, or if the laptop shows an address that starts with 169.254.

1. Open **Command Prompt** from the Start menu.
2. Type `ipconfig /release` and press Enter.
3. Type `ipconfig /renew` and press Enter. Wait up to a minute.
4. Type `ipconfig /flushdns` and press Enter.
5. Restart the laptop.

If that doesn't help, open Windows **Settings**, **Network & internet**, **Advanced network settings**, **Network reset**, then **Reset now**. The laptop restarts after 5 minutes. Afterwards you have to connect to Wi-Fi again and open QuillConnect once to set it up.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
