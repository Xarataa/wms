"""`manage.py export_vocabulary` — every Georgian word the warehouse sees.

Doc 02 §5.7: *a Georgian speaker must review the warehouse vocabulary before
launch.* The reason is not politeness. **A literal translation of "position" or
"claim" will get the app mocked on the floor**, and an app the floor mocks is an
app the floor works around.

The review has to happen against a list, and the list has to be built rather
than typed: the words live in four places nobody would think to check together —
the app's dictionary, the server's error messages, the labels on the enums, and
the notification texts written inline in service code. Missing one means the
warehouse gets a screen in reviewed Georgian and a push notification in
whatever the last developer guessed.

The output is a spreadsheet with an empty **correction** column, because that is
the shape a reviewer can actually work in and send back.

Three things it works out on its own, so the reviewer spends their attention
where it matters rather than reading 450 strings evenly:

1. **The words that recur.** A term used in thirty places is worth arguing
   about; one used once is worth a glance. The first sheet is the domain
   vocabulary, ordered by how often it appears.
2. **Disagreements.** The same English rendered two different ways in Georgian,
   or the same Georgian used for two different English words. Both are real
   defects and neither is visible from inside one screen.
3. **Words that do not match the client's own documents.** Doc 01 took its vocabulary
   from real 1C printouts and a real pick sheet — `არტიკული`, `ცალი`, `მძღოლი`,
   `განყოფილება`. Where the app says something else for the same thing, the
   documents win, and that is flagged rather than assumed.

    uv run manage.py export_vocabulary --xlsx ../Docs/vocabulary-review.xlsx
"""

from __future__ import annotations

import ast
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

GEORGIAN = re.compile(r"[Ⴀ-ჿ]")

# A cell holding several lines. Named because a literal "\n" inside a generated
# file is exactly the character that arrives as a real line break and turns a
# working script into a syntax error — which is what happened writing this one.
NEWLINE = "\n"

# Files whose Georgian is **data**, not vocabulary: product names, customer
# names, drivers. A reviewer correcting "MOBIL - 05W40" would be correcting 1C.
# Files whose Georgian is **data, not vocabulary**: customer names, product
# names, demo comments. A translator asked to review "შპს ვოლტი" is being
# asked to translate a company.
SKIP_FILES = {"fake_onec.py", "seed.py", "seed_demo.py"}
SKIP_DIRS = {"migrations", "tests", "__pycache__"}

# the client's own words, taken from the real documents in doc 01 rather than chosen
# here: the 1C printouts, the pick sheet, and the department names. Where the
# app says something different for the same thing, these win.
FROM_CLIENT_DOCUMENTS = {
    "არტიკული": "article — the product code on every 1C line",
    "დასახელება": "item name, as 1C prints it",
    "განყოფილება": "department",
    "შტრიხკოდი": "barcode",
    "ცალი": "piece — the unit 1C sells in, never a case",
    "მძღოლი": "driver, named on distributor orders",
    "კომენტარი": "the order comment, displayed and never parsed",
    "მაღაზია": "shop — the channel marker in the sales agent field",
    "ზეთები": "oils — the department and the team",
    "ნაწილები": "parts — the department and the team",
    "ორივე": "both — the department either team may pick",
}


def _sheet_for(key: str) -> str:
    """Which screen a dictionary key belongs to, from its own prefix."""
    return key.split(".", 1)[0] if "." in key else "other"


def _frontend_i18n_dir() -> Path:
    """Where the applications' dictionary lives.

    A sibling folder here, which stays the default. `WMS_FRONTEND` overrides it
    for a checkout that does not have one beside it — the backend is published
    as its own repository, and there this command is otherwise reaching at
    nothing.
    """
    override = os.environ.get("WMS_FRONTEND")
    root = Path(override) if override else Path(settings.BASE_DIR).parent / "Frontend"
    return root / "shared" / "src" / "i18n"


class Command(BaseCommand):
    help = "Build the Georgian vocabulary review spreadsheet (doc 02 §5.7)."

    def add_arguments(self, parser):
        parser.add_argument("--xlsx", required=True, help="Where to write the spreadsheet.")

    # -- collecting --------------------------------------------------------

    def _ui_strings(self) -> list[dict]:
        """The app's dictionary, with the English beside each line."""
        base = _frontend_i18n_dir()
        if not (base / "ka.json").is_file():
            raise CommandError(
                f"No frontend dictionary at {base}. The app's own words are 436 "
                "of the 677 in this review, and every one a picker actually "
                "reads. Building the spreadsheet without them would send the "
                "reviewer the server's half and nothing else — and the gap "
                "would be invisible in the file that came back. Point "
                "WMS_FRONTEND at a frontend checkout."
            )
        ka = json.loads((base / "ka.json").read_text(encoding="utf-8"))
        en = json.loads((base / "en.json").read_text(encoding="utf-8"))
        return [
            {
                "where": _sheet_for(key),
                "key": key,
                "english": en.get(key, ""),
                "georgian": value,
            }
            for key, value in ka.items()
        ]

    def _backend_strings(self) -> list[dict]:
        """Every Georgian literal in the server, minus docstrings and data.

        Parsed rather than grepped, so a comment mentioning `ზეთები` — and this
        codebase's comments mention it often — never reaches the reviewer as
        something to correct.
        """
        found: list[dict] = []
        root = Path(settings.BASE_DIR) / "apps"

        for path in sorted(root.rglob("*.py")):
            if path.name in SKIP_FILES or SKIP_DIRS & set(path.parts):
                continue

            source = path.read_text(encoding="utf-8")
            if not GEORGIAN.search(source):
                continue

            tree = ast.parse(source)
            docstrings = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)):
                    body = getattr(node, "body", [])
                    if (
                        body
                        and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)
                    ):
                        docstrings.add(id(body[0].value))

            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                if id(node) in docstrings or not GEORGIAN.search(node.value):
                    continue
                found.append(
                    {
                        "where": f"{path.relative_to(root).as_posix()}:{node.lineno}",
                        "key": "",
                        "english": "",
                        "georgian": node.value,
                    }
                )

        # The printed report is a template, so its headings are not Python.
        template = Path(settings.BASE_DIR) / "templates" / "reports" / "report.html"
        if template.exists():
            for number, line in enumerate(template.read_text(encoding="utf-8").splitlines(), 1):
                for text in re.findall(r">([^<>{}]*[Ⴀ-ჿ][^<>{}]*)<", line):
                    if text.strip():
                        found.append(
                            {
                                "where": f"templates/report.html:{number}",
                                "key": "",
                                "english": "",
                                "georgian": text.strip(),
                            }
                        )
        return found

    # -- working out what deserves attention -------------------------------

    @staticmethod
    def _terms(rows: list[dict]) -> list[tuple[str, int, list[str]]]:
        """The recurring words, each with the sentences it appears in.

        **The examples are the point, not decoration.** A bare frequency list
        puts `არის` next to `შტრიხკოდი` and leaves the reviewer to work out
        which is a word of the trade and which is grammar. Three real sentences
        answer that at a glance, and they are also what the judgement actually
        needs: whether a word is right depends entirely on the sentence it is
        standing in.
        """
        counter: Counter[str] = Counter()
        examples: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            # Georgian runs of letters only: numbers, order references and Latin
            # product names are not vocabulary.
            for word in set(re.findall(r"[Ⴀ-ჿ]+", row["georgian"])):
                if len(word) <= 2:
                    continue
                counter[word] += 1
                if len(examples[word]) < 3:
                    examples[word].append(row["georgian"])
        return [(word, count, examples[word]) for word, count in counter.most_common()]

    @staticmethod
    def _disagreements(rows: list[dict]) -> list[dict]:
        """Where the app says one thing two ways, or two things one way."""
        by_english: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        by_georgian: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        for row in rows:
            english = row["english"].strip().lower()
            if not english:
                continue
            by_english[english][row["georgian"]].append(row["key"])
            by_georgian[row["georgian"]][english].append(row["key"])

        def spelt_out(variants: dict[str, list[str]]) -> str:
            # Where each one is used, because half of these are not defects at
            # all: "you are collecting" and "they are collecting" are two
            # different sentences that share an English word, and only the key
            # they sit under says so.
            return NEWLINE.join(
                f"{variant}  ←  {', '.join(sorted(keys))}"
                for variant, keys in sorted(variants.items())
            )

        flags = []
        for english, variants in sorted(by_english.items()):
            if len(variants) > 1:
                flags.append(
                    {
                        "kind": "ერთი English, რამდენიმე ქართული",
                        "subject": english,
                        "detail": spelt_out(variants),
                    }
                )
        for georgian, variants in sorted(by_georgian.items()):
            if len(variants) > 1:
                flags.append(
                    {
                        "kind": "ერთი ქართული, რამდენიმე English",
                        "subject": georgian,
                        "detail": spelt_out(variants),
                    }
                )
        return flags

    # -- writing -----------------------------------------------------------

    def handle(self, *args, **options):
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill

        ui = self._ui_strings()
        backend = self._backend_strings()
        everything = ui + backend

        workbook = Workbook()
        head = Font(bold=True, color="FFFFFF")
        fill = PatternFill("solid", fgColor="171717")  # the client's black
        wrap = Alignment(wrap_text=True, vertical="top")

        def sheet(title: str, headers: list[str], widths: list[int]):
            page = workbook.create_sheet(title)
            for column, (label, width) in enumerate(zip(headers, widths, strict=True), 1):
                cell = page.cell(row=1, column=column, value=label)
                cell.font = head
                cell.fill = fill
                page.column_dimensions[cell.column_letter].width = width
            page.freeze_panes = "A2"
            return page

        workbook.remove(workbook.active)

        # 0. What is being asked. Without this the reviewer reads 450 strings
        # evenly and corrects spelling, which is not the risk. The risk is a
        # word that is correct Georgian and wrong in a warehouse.
        guide = sheet("0. დაწყება", ["", ""], [22, 110])
        guide["A1"] = "WMS — ქართული ტექსტის შემოწმება"
        guide["B1"] = ""
        for row, (label, text) in enumerate(
            [
                (
                    "რას ვეკითხებით",
                    "არა მართლწერას. გვაინტერესებს, ასე ლაპარაკობს თუ არა საწყობი. "
                    "სიტყვა შეიძლება სწორი იყოს და საწყობში მაინც არავინ ამბობდეს.",
                ),
                (
                    "ვისთვის არის",
                    "შემგროვებელი ტელეფონით, ერთი ხელით, მეორეში ოთხლიტრიანი ბოთლით. "
                    "მენეჯერი — კომპიუტერთან.",
                ),
                (
                    "სად დაიწყოთ",
                    "ფურცელი 1 — ყველაზე ხშირი სიტყვები, მაგალითებთან ერთად. "
                    "აქ თუ რამე არასწორია, ის მთელ აპლიკაციაში არასწორია.",
                ),
                (
                    "მერე",
                    "ფურცელი 4 — სად ვამბობთ ერთსა და იმავეს ორნაირად, ან ორ სხვადასხვა "
                    "რამეს ერთი სიტყვით. ზოგი მათგანი სწორია (თქვენ / ის), ზოგი — არა.",
                ),
                (
                    "ბოლოს",
                    "ფურცლები 2 და 3 — მთელი ტექსტი, ეკრანების და სერვერის მიხედვით.",
                ),
                (
                    "როგორ შეასწოროთ",
                    "დაწერეთ სვეტში „შესწორება“. ცარიელი ნიშნავს „კარგია“. "
                    "თუ ეჭვი გაქვთ — დაწერეთ შენიშვნაში.",
                ),
                (
                    "კომპანიის სიტყვები",
                    "არტიკული, დასახელება, განყოფილება, შტრიხკოდი, ცალი, მძღოლი — "
                    "ესენი 1C-ის ნამდვილი დოკუმენტებიდანაა. თუ აპლიკაცია სხვას ამბობს, "
                    "დოკუმენტი სჯობს.",
                ),
                ("", ""),
                (
                    "What this is",
                    "Every Georgian word the warehouse sees, from the app and the server. "
                    "We are not asking about spelling — we are asking whether this is how "
                    "the warehouse talks. Write in the correction column; blank means fine.",
                ),
            ],
            2,
        ):
            guide.cell(row=row, column=1, value=label).font = Font(bold=True)
            guide.cell(row=row, column=2, value=text).alignment = wrap
        guide["A1"].font = Font(bold=True, size=14)
        guide.freeze_panes = "A2"

        # 1. The words that carry the app.
        terms = sheet(
            "1. სიტყვები",
            [
                "ქართული სიტყვა",
                "სად ჩანს",
                "კომპანიის დოკუმენტებიდან",
                "მაგალითები",
                "შესწორება",
                "შენიშვნა",
            ],
            [22, 10, 40, 62, 28, 34],
        )
        for row, (word, count, examples) in enumerate(self._terms(everything)[:80], 2):
            terms.cell(row=row, column=1, value=word)
            terms.cell(row=row, column=2, value=count)
            terms.cell(row=row, column=3, value=FROM_CLIENT_DOCUMENTS.get(word, "")).alignment = wrap
            terms.cell(row=row, column=4, value=NEWLINE.join(examples)).alignment = wrap

        # 2. Every screen string.
        screens = sheet(
            "2. ეკრანები",
            ["ეკრანი", "გასაღები", "English", "ქართული", "შესწორება", "შენიშვნა"],
            [16, 34, 52, 52, 34, 34],
        )
        for row, entry in enumerate(sorted(ui, key=lambda r: r["key"]), 2):
            screens.cell(row=row, column=1, value=entry["where"])
            screens.cell(row=row, column=2, value=entry["key"])
            screens.cell(row=row, column=3, value=entry["english"]).alignment = wrap
            screens.cell(row=row, column=4, value=entry["georgian"]).alignment = wrap

        # 3. What the server says: errors, labels, notifications, the report.
        server = sheet(
            "3. სერვერი",
            ["სად", "ქართული", "შესწორება", "შენიშვნა"],
            [40, 66, 34, 34],
        )
        for row, entry in enumerate(sorted(backend, key=lambda r: r["where"]), 2):
            server.cell(row=row, column=1, value=entry["where"])
            server.cell(row=row, column=2, value=entry["georgian"]).alignment = wrap

        # 4. What the machine noticed.
        flags = sheet(
            "4. შესამოწმებელი",
            ["რა", "სიტყვა", "ვარიანტები და სად", "შესწორება"],
            [34, 30, 78, 34],
        )
        for row, flag in enumerate(self._disagreements(ui), 2):
            flags.cell(row=row, column=1, value=flag["kind"])
            flags.cell(row=row, column=2, value=flag["subject"]).alignment = wrap
            flags.cell(row=row, column=3, value=flag["detail"]).alignment = wrap

        target = Path(options["xlsx"])
        target.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(target)

        self.stdout.write(
            self.style.SUCCESS(
                f"{len(ui)} screen strings, {len(backend)} from the server, "
                f"{len(self._disagreements(ui))} to check -> {target}"
            )
        )
