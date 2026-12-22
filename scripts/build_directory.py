"""Generate data/directory.json: 400 invented employees. Same seed, same people.

Surnames are built from word parts so they are plainly synthetic. Any match with a real person is chance.
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).parents[1] / "data" / "directory.json"
TODAY = date(2026, 12, 1)
FIRST = [
    "Ada",
    "Alba",
    "Amon",
    "Anya",
    "Aric",
    "Asha",
    "Bela",
    "Bram",
    "Caio",
    "Cato",
    "Ceri",
    "Cleo",
    "Dara",
    "Davi",
    "Dima",
    "Edda",
    "Eero",
    "Elif",
    "Emre",
    "Enzo",
    "Esme",
    "Fern",
    "Finn",
    "Gala",
    "Gwen",
    "Hana",
    "Hugo",
    "Ida",
    "Ilse",
    "Imre",
    "Ines",
    "Iona",
    "Isla",
    "Ivo",
    "Jago",
    "Jana",
    "Jory",
    "Juno",
    "Kaia",
    "Kofi",
    "Lars",
    "Leda",
    "Lena",
    "Lior",
    "Lola",
    "Luca",
    "Maia",
    "Mila",
    "Mira",
    "Nadia",
    "Nell",
    "Nico",
    "Nils",
    "Noor",
    "Odin",
    "Ola",
    "Oona",
    "Otto",
    "Pia",
    "Priya",
    "Quin",
    "Rafi",
    "Remy",
    "Rhea",
    "Rosa",
    "Ruth",
    "Sami",
    "Sana",
    "Sven",
    "Tala",
    "Tara",
    "Theo",
    "Tova",
    "Uma",
    "Una",
    "Vera",
    "Vito",
    "Wren",
    "Xeni",
    "Yara",
    "Yuki",
    "Zara",
    "Zeno",
]
HEAD = [
    "Amber",
    "Bramble",
    "Brindle",
    "Candle",
    "Copper",
    "Cinder",
    "Dapple",
    "Ember",
    "Fennel",
    "Glimmer",
    "Hazel",
    "Juniper",
    "Kettle",
    "Lantern",
    "Marble",
    "Nettle",
    "Orchard",
    "Pebble",
    "Quill",
    "Russet",
    "Saffron",
    "Tansy",
    "Thimble",
    "Umber",
    "Velvet",
    "Willow",
    "Yarrow",
    "Zephyr",
]
TAIL = [
    "beck",
    "bourne",
    "combe",
    "croft",
    "dale",
    "fen",
    "field",
    "garth",
    "holt",
    "hurst",
    "leigh",
    "marsh",
    "mere",
    "moor",
    "ridge",
    "shaw",
    "stead",
    "thorpe",
    "wick",
    "worth",
]
OFFICES = ["Port Ellory"] * 50 + ["Marram Point"] * 27 + ["Dunlow"] * 23
DEPARTMENTS = {
    "Operations": (118, "Operations Coordinator"),
    "Warehouse": (92, "Warehouse Associate"),
    "Customer Service": (48, "Customer Service Advisor"),
    "Finance": (32, "Finance Analyst"),
    "Sales": (34, "Account Manager"),
    "Customs": (22, "Customs Specialist"),
    "People": (14, "People Partner"),
    "Legal": (7, "Legal Counsel"),
    "Communications": (6, "Communications Officer"),
}
IT = [
    ("Oona Lanternfield", "IT Lead", "it_lead"),
    ("Kofi Pebbleworth", "Service Desk Technician", "technician"),
    ("Tova Marblecroft", "Service Desk Technician", "technician"),
    ("Emre Russetmoor", "Service Desk Technician", "technician"),
    ("Priya Yarrowdale", "Network Engineer", "technician"),
    ("Nils Copperbeck", "Hardware Lead", "technician"),
    ("Hana Velvetridge", "Microsoft 365 Engineer", "technician"),
    ("Remy Cinderholt", "Security Analyst", "technician"),
]
EXECUTIVES = [
    ("Rowan Larkspire", "Chief Executive Officer", "Executive"),
    ("Isolde Thimblegarth", "Chief Financial Officer", "Executive"),
    ("Caspian Nettleshaw", "Chief Operating Officer", "Executive"),
    ("Linnea Umberleigh", "People Director", "Executive"),
]


def main() -> None:
    rng = random.Random(42)
    used: set[str] = set()
    people: list[dict[str, object]] = []

    def add(name: str, title: str, dept: str, office: str, role: str, manager: str | None) -> str:
        used.add(name)
        eid = f"QF{len(people) + 1:04d}"
        people.append(
            {
                "employee_id": eid,
                "name": name,
                "email": name.lower().replace(" ", ".") + "@quillhaven.example",
                "department": dept,
                "title": title,
                "manager_id": manager,
                "location": office,
                "role": role,
                "is_executive": dept == "Executive",
                "account_status": "active",
                "mfa_status": "registered",
                "failed_logins": 0,
                "last_password_change": (TODAY - timedelta(days=rng.randint(3, 700))).isoformat(),
                "phone": f"+44 1632 960{len(people) % 1000:03d}",  # Ofcom range reserved for fiction
            }
        )
        return eid

    def new_name() -> str:
        while True:
            name = f"{rng.choice(FIRST)} {rng.choice(HEAD)}{rng.choice(TAIL)}"
            if name not in used:
                return name

    ceo = add(*EXECUTIVES[0], "Port Ellory", "employee", None)
    execs = [add(n, t, d, "Port Ellory", "employee", ceo) for n, t, d in EXECUTIVES[1:]]
    lead = add(IT[0][0], IT[0][1], "IT", "Port Ellory", IT[0][2], execs[1])
    for n, t, r in IT[1:]:
        add(n, t, "IT", rng.choice(OFFICES), r, lead)
    # The employee in the demo story: locked out after saving an old password.
    add("Mira Quillmere", "Route Planner", "Operations", "Marram Point", "employee", execs[1])
    for dept, (count, title) in DEPARTMENTS.items():
        head = add(new_name(), f"Head of {dept}", dept, "Port Ellory", "employee", rng.choice(execs))
        managers = [head]
        for i in range(count - 1):
            is_manager = i < count // 15
            office = "Dunlow" if dept == "Warehouse" and rng.random() < 0.6 else rng.choice(OFFICES)
            title_i = f"{dept} Team Manager" if is_manager else title
            eid = add(
                new_name(), title_i, dept, office, "employee", head if is_manager else rng.choice(managers)
            )
            if is_manager:
                managers.append(eid)
    while len(people) < 400:
        add(new_name(), "Warehouse Associate", "Warehouse", "Dunlow", "employee", managers[0])

    ordinary = [p for p in people if p["role"] == "employee" and not p["is_executive"]]
    mira = next(p for p in people if p["name"] == "Mira Quillmere")
    ordinary.remove(mira)
    mira |= {"account_status": "locked", "failed_logins": 7, "last_password_change": "2026-11-30"}
    picks = rng.sample(ordinary, 40)
    for p in picks[:14]:
        p |= {"account_status": "locked", "failed_logins": rng.randint(6, 12)}
    for p in picks[14:26]:
        p |= {"account_status": "disabled"}
    for p in picks[26:]:
        p |= {"mfa_status": rng.choice(["not_registered", "reset_pending"])}
    note = "Quillhaven Freight is a fictional company. Every person here is invented."
    OUT.write_text(json.dumps({"_note": note, "employees": people}, indent=1) + "\n")
    print(f"{len(people)} employees written to {OUT.name}")


if __name__ == "__main__":
    main()
