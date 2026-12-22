---
id: KB-059
title: "The laptop asks for a BitLocker recovery key"
category: devices
systems: [bitlocker, laptop]
last_reviewed: 2026-07-09
owner_team: Security
audience: employee
---

A blue screen asking for a 48-digit key means that Windows noticed a change, such as an update to the laptop's firmware or a different dock. Your files are safe.

1. Unplug the dock and every USB device, then restart. This alone often fixes it.
2. If the screen comes back, open https://mfa.quillhaven.example on your phone, sign in and select **Devices**.
3. Choose your laptop, then **View BitLocker keys**. Match the first 8 characters of the **Key ID** with the one on the blue screen.
4. Type the 48-digit key on the laptop.

If you can't sign in on your phone, call extension 4357. We verify that it's you and that the laptop is yours before we read out a key. If it asks for a key every time you start the laptop, raise a ticket.

---

*Quillhaven Freight is a fictional company. This article is demo data.*
