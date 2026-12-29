"""Personal spending paths supported by statement evidence."""

import re
import unicodedata

from ..config import get_settings
from ..models import Transaction, TransactionType
from ..private_rules import local_rules
from ..taxonomy import (
    CARE, CLOTHING, DIGITAL, DINING, EDUCATION, ELECTRONICS, FINANCIAL_SERVICES, FITNESS,
    GROCERIES, HEALTH, HEALTH_INSURANCE, HOME, INSURANCE, LEISURE, RENT, RENTAL_DEPOSIT, TRANSPORT, TRAVEL, household_retailer_path,
)


_GROCERS = (
    ("HIT", r"hit supermarkt|supermarkt ullrich|hit verbrauchermarkt"),
    ("Globus", r"globus markthalle"), ("Marktkauf", r"marktkauf"), ("tegut", r"tegut"),
    ("famila", r"famila"),
    ("ALDI", r"aldi"), ("EDEKA", r"edeka"), ("LIDL", r"lidl"), ("REWE", r"rewe"),
    ("PENNY", r"penny"), ("NETTO", r"netto"), ("KAUFLAND", r"kaufland"),
    ("Caprabo", r"caprabo"), ("Condis", r"condis"), ("Esclat", r"esclat"),
    ("Bon Preu", r"bon preu"), ("Coaliment", r"coaliment"), ("Alcampo", r"alcampo"),
)
_DRUGSTORES = {"rossmann": "Rossmann", "dm drogerie": "dm", "budni": "Budni"}
_CLOTHING_RETAILERS = (
    ("About You", r"about you"), ("Uniqlo", r"uniqlo"), ("Weekday", r"weekday"),
    ("Jack & Jones", r"jack[\s.&]+jones"), ("Celio", r"celio"),
    ("Pull & Bear", r"pull and bear"), ("Sox Shop", r"sox shop"), ("H&M", r"hm es\d+"),
    ("BSTN", r"bstn store"),
)
_CA_NAME = re.compile(r"\bC\s*&\s*A\b", re.IGNORECASE)
_BANK_ACCOUNT_FEE_TEXT = (
    r"entgeltabschluss|kontofuhrungs(?:gebuhr|entgelt)|kreditkartengebuhr"
    r"|bank fees?|account maintenance fee|credit card annual fee|cotisation annuelle carte bancaire"
)
_BANK_ACCOUNT_FEE = re.compile(r"\b(?:" + _BANK_ACCOUNT_FEE_TEXT + r")\b")
# ExternalPurpose1Code uses these codes for a specific expense rather than a payment channel.
_CAMT_SPENDING_PURPOSES = {
    "EDUC": (EDUCATION, "Tuition and semester fees"),
    "ELEC": (HOME, "Electricity"),
    "GASB": (HOME, "Gas"),
    "PHON": (DIGITAL, "Telephone bills"),
    "UBIL": (HOME, "Utilities"),
    "WTER": (HOME, "Water"),
}
_MCC = {
    "5411": (GROCERIES, "Supermarkets"),
    "5462": (GROCERIES, "Bakery"),
    "5651": (CLOTHING, "Clothing stores"),
    "5812": (DINING, "Restaurants"),
    "5814": (DINING, "Fast Food"),
    "7011": (TRAVEL, "Accommodation"),
    "7210": (HOME, "Laundry"),
    "7230": (CARE, "Personal services"),
    "5541": (TRANSPORT, "Fuel"),
}
_RULES = (
    (TRAVEL, "Car rental", r"car rent(?:al)?|rent a car|pkw[- ]?miete|mietwagen|autovermietung"),
    (TRANSPORT, "Bike rental", r"(?:bicycle|bike) rental|rent a bike|fahrrad[- ]?(?:verleih|miete)"),
    (RENTAL_DEPOSIT, RENTAL_DEPOSIT, r"mietkaution(?:srate)?|wohnungskaution|kaution fur (?:die )?wohnung|(?:rent|rental|tenancy) (?:security )?deposit"),
    (RENT, "Rent", r"miete|rent|monatsmiete|wohnungsmiete|(?:brutto|netto|monats)?(?:kalt|warm)miete|mietzahlung"),
    (FINANCIAL_SERVICES, "Account fees", _BANK_ACCOUNT_FEE_TEXT),
    (HEALTH, HEALTH_INSURANCE, r"mawista|(?:reise)?krankenversicherung|krankenkasse|(?:health|medical) insurance|assurance maladie|seguro medico"),
    (INSURANCE, "Insurance Premiums", r"(?:hausrat|(?:privat)?haftpflicht|kfz|rechtsschutz)?versicherung\w*|insurance|awp p.c"),
    (DIGITAL, "AI Services", r"openai|chatgpt"),
    (DIGITAL, "Cloud Storage", r"google one"),
    (DIGITAL, "Mobile plans", r"mobilfunk|mobile plan|prepaid sim"),
    (DIGITAL, "Music Streaming", r"spotify"),
    (FITNESS, "Fitness facilities", r"rsg group|mcfit|john reed fitness"),
    (LEISURE, "Event Tickets", r"eventim|concert tickets?|konzertkarten?|theatre tickets?|theaterkarten?"),
    (LEISURE, "Cinema", r"cinema|kino|kinotickets?|cinemaxx|cineplex|movie tickets?"),
    (LEISURE, "Attractions", r"freizeitpark|amusement park|theme park|erlebnispark|schaustellerbetrieb"),
    (LEISURE, "Nightlife", r"nightclub|nachtclub|jazzclub|live music club"),
    (LEISURE, "Museums and exhibitions", r"art exhibition|exhibition tickets?|ausstellungstickets?"),
    (LEISURE, "Video games", r"steamgames(?:[. ]com)?|steam wallet|store[.]steampowered[.]com"),
    (FITNESS, "Sporting goods", r"decathlon"),
    (EDUCATION, "Tuition and semester fees", r"semesterbeitrag|studiengebuhr|tuition|universitat.*(?:wintersemester|sommersemester)"),
    (TRANSPORT, "Local public transport", r"deutschlandticket|semesterticket"),
    (DINING, "University Dining", r"mensa"),
    (TRAVEL, "Accommodation", r"hotel|hostal"),
    (DINING, "Cafes", r"cafe|espresso house"),
    (DINING, "Burgers", r"mc\s?donalds?|burger king|five guys|burgers?\s*(?:restaurant|grill|house|bar|(?:and|&|\+|u)\s*(?:noodles?|fries|pizza))"),
    (DINING, "Döner and kebab", r"doner|doener|keba[bp]|d[ao][.?]ner"),
    (DINING, "Fast Food", r"kfc|smullers|imbiss|telepizza|pommes(?:bude|stand| frites)"),
    (DINING, "Restaurants", r"restaurant|rest(?=\.)|grillhaus|hofbr(?:a|ae)u (?:haus|wirtshaus)"),
    (DINING, "Food Rescue", r"too good to go"),
    (TRAVEL, "Intercity travel", r"flixbus|blablacar|fernverkehr|intercity|ice fahrkarte"),
    (TRANSPORT, "Rail", r"deutsche bahn|db vertrieb"),
    (TRANSPORT, "Metro", r"metro (?:ticket|transit|[a-z]+ city)"),
    (TRANSPORT, "Local buses", r"city bus|tmb bus|moventis|sagales"),
    (TRANSPORT, "Local public transport", r"ovpay"),
    (TRANSPORT, "Taxi services", r"taxi|[a-z]+taxi"),
    (TRANSPORT, "Fuel", r"aral|cedipsa"),
    (TRAVEL, "Flights", r"flight|flugticket|billete de avion"),
    (CLOTHING, "Clothing", "|".join([pattern for _, pattern in _CLOTHING_RETAILERS] + ["modas"])),
    (HOME, "Household goods", r"ikea|office chair|desk chair|burostuhl|schreibtisch|wasserfilterkanne|haushaltswaren|household goods|homeware"),
    (HOME, "Laundry", r"laundromat|launderette|waschsalon|coin laundry"),
    (HOME, "Flowers and plants", r"blume\s*2000"),
    (ELECTRONICS, "Audio equipment", r"powerbeats|earbuds|headphones|kopfh[oö]rer"),
    (ELECTRONICS, "Computer equipment", r"proshop|usb cable|usb kabel|(?:dell|acer|asus|samsung)(?: [a-z0-9]+){0,4} monitor|computer monitor"),
    (HEALTH, "Pharmacy", r"apotheke|farmacia|pharmacy"),
    (FITNESS, "Sports Nutrition", r"bulk\.com|bulk com|biotechusa"),
    (CARE, "Drugstores", "|".join(_DRUGSTORES)),
    (CARE, "Beauty and fragrance", r"flaconi"),
    (CARE, "Personal services", r"one hundred restrooms"),
    (GROCERIES, "Bakery", r"backerei|bakery|boulangerie|panaderia|panificio|konditorei|ditsch|allwoerden|pastissers"),
    (GROCERIES, "Groceries", r"supermercado|hipermercat|proxim"),
)
_PATTERNS = [(group, label, re.compile(r"\b(?:" + pattern + r")\b")) for group, label, pattern in _RULES]
_PURPOSE_RULES = (
    (GROCERIES, "Supermarkets", r"grocery (?:shopping|order)|lebensmitteleinkauf|compra de alimentos"),
    (CLOTHING, "Shoe repairs", r"shoe repairs?|schuhreparatur|neubesohlung|reparation des chaussures|reparacion de calzado"),
    (HOME, "Household goods", r"bookcase|bucherregal|etagere a livres|estanteria para libros"),
    (HEALTH, "Dental care", r"dental cleaning|zahnreinigung|nettoyage dentaire|limpieza dental"),
    (TRAVEL, "Intercity travel", r"billet de train international|international train ticket|billete de tren internacional"),
    (DIGITAL, "Internet plans", r"glasfaser(?:gebuhr|anschluss|tarif|vertrag)|abonnement fibre optique|fiber internet subscription"),
    (LEISURE, "Museum tickets", r"museumseintritt|museum tickets?|entradas? al museo|billets? d['’]entree au musee"),
    (EDUCATION, "Tuition and semester fees", r"frais d['’]inscription universitaire|matricula universitaria"),
    (DINING, "Restaurants", r"menu del dia"),
    (INSURANCE, None, r"hausrat jahrespolice|home insurance premium|prima del seguro de hogar"),
)
_PURPOSE_PATTERNS = [(root, label, re.compile(r"\b(?:" + pattern + r")\b")) for root, label, pattern in _PURPOSE_RULES]
_GROCER_PATTERNS = [(label, re.compile(r"\b(?:" + pattern + r")\b")) for label, pattern in _GROCERS]
_CLOTHING_PATTERNS = [(label, re.compile(r"\b(?:" + pattern + r")\b")) for label, pattern in _CLOTHING_RETAILERS]
_MARKETPLACE = re.compile(r"\b(?:amazon|ebay|temu)\b")
_PAYMENT_INTERMEDIARY = re.compile(r"\b(?:klarna|paypal)\b")
_PROCESSOR_ONLY_DESCRIPTION = re.compile(
    r"(?:"
    r"(?:klarna|paypal)(?: (?:card )?(?:payment|settlement|zahlung))?"
    r"|(?:card payment|payment|zahlung|paiement) (?:via|through|uber|routed by) (?:klarna|paypal)"
    r")(?:[ ,.:#-]+(?:order|reference|ref|bestellung|referenz))?"
    r"(?:[ ,.:#-]+[a-z]*\d[a-z0-9-]*)?"
)
_KLARNA_MERCHANT = re.compile(r"^[A-Z0-9]{26},\s*([^,]+),\s*[a-fA-F0-9]{32,64},\s*[^,]+,")
_KLARNA_NUMERIC_REFERENCE = re.compile(
    r"^[A-Z0-9]{26},\s*([^,]+),\s*\d{16,25},\s*\d{12,25}\s+"
    r"DATUM\s+\d{2}\.\d{2}\.\d{4},\s*\d{2}\.\d{2}\s+UHR\b",
    re.IGNORECASE,
)
_KLARNA_MERCHANT_DATE = re.compile(
    r"^[A-Z0-9]{26},\s*([A-Z0-9][A-Z0-9.-]*\.(?:com|de|eu))(?:de)?"
    r"\s+DATUM\s+\d{2}\.\d{2}\.\d{4},\s*\d{2}\.\d{2}\s+UHR$",
    re.IGNORECASE,
)
_NAMED_PURCHASE = re.compile(r"^(?:purchase at|einkauf bei)\s+([^·|,]+?)(?:\s*[·|,]|$)", re.IGNORECASE)
_TRAVEL_PLATFORM = re.compile(r"\b(?:airbnb|edreams|booking[. ]com)\b")
_TRAVEL_LODGING = re.compile(r"\b(?:hotel|hostal|accommodation|unterkunft)\b")
_TRAVEL_FLIGHT = re.compile(r"\b(?:flights?|flugticket|billete de avion)\b")
_AMAZON_PLAN_TITLE = re.compile(r"(?:prime video|amazon prime(?: video)?|kindle unlimited)(?: membership| subscription)?")
_CARD_ACCEPTOR = re.compile(r"^([^/]+)/[^/]*/[^/]*/[A-Z]{2}(?:/\d+)?$", re.IGNORECASE)
_OVPAY_REFERENCE = re.compile(r"^NLOV[A-Z0-9]+/[^/]*/(?:WWW\.)?OVPAY\b", re.IGNORECASE)
_VENUE_CATEGORIES = {"University Dining", "Cafes"}


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def has_bank_account_fee_evidence(text: str) -> bool:
    return bool(_BANK_ACCOUNT_FEE.search(_fold(text)))


def is_ca_retailer(*fields: str | None) -> bool:
    for field in fields:
        if not field:
            continue
        name = _merchant_text(field)
        if _CA_NAME.search(name):
            return True
        # A bare CA is ambiguous. Check the structured branch, city and country.
        if _CARD_ACCEPTOR.fullmatch(field.strip()):
            _, street, city, country, *_ = field.strip().split("/")
            branch = re.fullmatch(r"\d{3,5}\s+ca\s+(.+)", _fold(name))
            if (branch and street.strip() and country.upper() == "DE"
                    and branch[1] == _fold(city.strip())):
                return True
    return False


def _merchant_text(value: str) -> str:
    value = value.strip()
    if _OVPAY_REFERENCE.match(value):
        return "ovpay"
    # Card records sometimes put the street and city next to the merchant name.
    match = _CARD_ACCEPTOR.fullmatch(value)
    name = match.group(1).strip() if match else value
    return local_rules().aliases.get(_fold(name.split("/", 1)[0].strip()), name)


def purchase_path(tx: Transaction) -> list[str] | None:
    if tx.amount >= 0 or tx.transaction_type not in {TransactionType.EXPENSE, TransactionType.FEE}:
        return None
    path = _text_purchase_path(tx)
    metadata = tx.raw_metadata or {}
    code = str(metadata.get("merchant_category_code") or "").strip()
    if tx.transaction_type == TransactionType.EXPENSE and code in _MCC:
        group, label = _MCC[code]
        if path and path[1] != group:
            return None
        path = path or ["Expenses", group, label]
    if tx.transaction_type != TransactionType.EXPENSE or metadata.get("credit_debit_indicator") != "DBIT":
        return path
    purpose = _CAMT_SPENDING_PURPOSES.get(str(metadata.get("purpose_code") or ""))
    if not purpose:
        return path
    root, label = purpose
    if not path:
        return ["Expenses", root, label]
    if path[1] != root:
        return None
    if path[:3] == ["Expenses", root, label]:
        return path
    return ["Expenses", root]


def _text_purchase_path(tx: Transaction) -> list[str] | None:
    fields = [tx.ultimate_creditor, tx.counterparty, tx.original_description]
    identity = _fold(" ".join(_merchant_text(field) for field in fields if field))
    metadata = tx.raw_metadata or {}
    item_title = str(metadata.get("item_title") or "")
    title = _fold(item_title).strip()
    fields.append(item_title)
    if tx.transaction_type == TransactionType.FEE:
        return ["Expenses", FINANCIAL_SERVICES]
    creditor = _fold(_merchant_text(tx.ultimate_creditor or ""))
    counterparty = _fold(_merchant_text(tx.counterparty or ""))
    description = _fold(_merchant_text(tx.original_description or ""))
    if _PAYMENT_INTERMEDIARY.search(counterparty):
        if title:
            identity = title
        elif creditor and not _PAYMENT_INTERMEDIARY.search(creditor):
            identity = creditor
        elif re.search(r"\bklarna\b", counterparty):
            # Sparkasse records a merchant between the two identifiers in some Klarna payments.
            remittance = metadata.get("remittance_information")
            entries = remittance if isinstance(remittance, list) else []
            for entry in [*entries, tx.original_description]:
                if not isinstance(entry, str):
                    continue
                entry = entry.strip()
                if match := (_KLARNA_MERCHANT.match(entry) or _KLARNA_NUMERIC_REFERENCE.match(entry)
                             or _KLARNA_MERCHANT_DATE.fullmatch(entry)
                             or _NAMED_PURCHASE.match(entry)):
                    identity = _fold(match.group(1))
                    break
    elif not title and _PROCESSOR_ONLY_DESCRIPTION.fullmatch(description):
        # A channel-only note does not cancel the separately named merchant.
        identity = creditor or counterparty or identity

    purpose = title or description
    if _AMAZON_PLAN_TITLE.fullmatch(purpose):
        return ["Expenses", DIGITAL, "Digital subscriptions"]
    if _MARKETPLACE.search(identity) or _PAYMENT_INTERMEDIARY.search(identity):
        if not title:
            return None
        identity = title
        fields = [item_title]

    if is_ca_retailer(*fields):
        return ["Expenses", CLOTHING, "Clothing stores", "C&A"]
    # The standalone German stall label is ambiguous in other languages.
    if re.fullmatch(r"pommes/[^/]*/[^/]+/DEU?(?:/\d+)?", (tx.ultimate_creditor or "").strip(), re.I):
        return ["Expenses", DINING, "Fast Food"]
    if tx.ultimate_creditor and _CARD_ACCEPTOR.fullmatch(tx.ultimate_creditor.strip()):
        _, _, city, country, *_ = tx.ultimate_creditor.strip().split("/")
        if city.strip() and creditor in {"metro " + _fold(city.strip()), _fold(city.strip()) + " metro"}:
            return (["Expenses", TRAVEL, "Transport at destination", "Metro"]
                    if country.upper() != get_settings().home_country else ["Expenses", TRANSPORT, "Local public transport", "Metro"])
    if "steam" in {identity, creditor, counterparty, description}:
        return ["Expenses", LEISURE, "Video games"]
    if _TRAVEL_PLATFORM.search(identity):
        travel_purpose = title or identity
        lodging = bool(_TRAVEL_LODGING.search(travel_purpose))
        flight = bool(_TRAVEL_FLIGHT.search(travel_purpose))
        label = "Travel Booking Platforms"
        if lodging != flight:
            label = "Accommodation" if lodging else "Flights"
        return ["Expenses", TRAVEL, label]
    if result := household_retailer_path(identity, identity):
        return result
    grocers = {name for name, pattern in _GROCER_PATTERNS if pattern.search(identity)}
    # A surname alone is ambiguous. Require a numbered German shop terminal.
    if re.fullmatch(r"(?:hit\s+)?ullrich\s+fil(?:iale)?\.?\s*\d{2,6}/[^/]*/[^/]+/DEU?",
                    (tx.ultimate_creditor or "").strip(), re.I):
        grocers.add("HIT")
    grocery_path = ["Expenses", GROCERIES, "Supermarkets"]
    if len(grocers) == 1:
        grocery_path.extend(grocers)
    foreign_location = any(
        match and match.group(1).upper() != get_settings().home_country
        for field in (tx.ultimate_creditor, tx.original_description)
        if field
        for match in [re.search(r"/([A-Z]{2})(?:/\d+)?\s*$", field, re.IGNORECASE)]
    )
    for root, label, pattern in _PATTERNS:
        if pattern.search(identity):
            if label == "Accommodation":
                return ["Expenses", TRAVEL, "Accommodation"]
            if label in {"Intercity travel", "Flights", "Car rental"}:
                return ["Expenses", TRAVEL, label]
            if root == TRANSPORT and foreign_location:
                path = ["Expenses", TRAVEL, "Transport at destination"]
                return [*path, label] if label != "Local public transport" else path
            if label in {"Metro", "Local buses"}:
                return ["Expenses", root, "Local public transport", label]
            if label == "Drugstores":
                retailers = {_DRUGSTORES[value] for value in pattern.findall(identity)}
                if len(retailers) == 1:
                    return ["Expenses", root, label, retailers.pop()]
            if label == "Groceries":
                return grocery_path
            if label == "Clothing":
                retailers = {name for name, pattern in _CLOTHING_PATTERNS if pattern.search(identity)}
                if len(retailers) == 1:
                    return ["Expenses", root, "Clothing stores", retailers.pop()]
                return ["Expenses", root, "Clothing stores"]
            if label in {"Burgers", "Döner and kebab"}:
                details = ["McDonald’s"] if label == "Burgers" and re.search(r"\bmc\s?donalds?\b", identity) else []
                return ["Expenses", root, "Fast Food", label, *details]
            return ["Expenses", root] if root in {RENT, RENTAL_DEPOSIT, INSURANCE, FINANCIAL_SERVICES} else ["Expenses", root, label]
    if grocers:
        return grocery_path

    matches = {(root, label) for root, label, pattern in _PURPOSE_PATTERNS if pattern.search(purpose)}
    if len(matches) == 1:
        root, label = matches.pop()
        return ["Expenses", root, *([label] if label else [])]
    return None


def detail_evidence_path(tx: Transaction, anchor: list[str]) -> list[str]:
    """Find a specific venue supported by the statement within a category."""
    if anchor[-1] not in _VENUE_CATEGORIES:
        return anchor
    text = _fold(" ".join(
        _merchant_text(field) for field in (tx.ultimate_creditor, tx.counterparty, tx.original_description) if field
    ))
    matches = {label for phrase, label in local_rules().venues.get(anchor[-1], {}).items()
               if re.search(r"\b" + re.escape(phrase) + r"\b", text)}
    if not matches:
        prefix = "mensa" if anchor[-1] == "University Dining" else "cafe"
        for field in (tx.ultimate_creditor, tx.counterparty, tx.original_description):
            if not field:
                continue
            name = _fold(_merchant_text(field))
            if "/" in name:
                continue
            name = re.split(
                r"\s+(?:dankt|vielen dank|thank you|kartenzahlung|"
                r"(?:(?:first|second|third|repeat)\s+)?(?:booking|purchase|payment|receipt))\b", name,
            )[0]
            match = re.fullmatch(prefix + r"\s+([^\W\d_]+(?:[ -][^\W\d_]+){0,2})", name)
            if not match:
                continue
            venue = match[1]
            if len(venue) < 3 or set(venue.split()) & {
                "example", "generic", "general", "receipt", "payment", "card", "unknown",
                "debit", "transaction", "purchase", "food", "coffee", "restaurant",
            }:
                continue
            label = venue.title().replace(" Campus", " campus")
            matches.add(label if prefix == "mensa" else "Café " + label)
    if len(matches) == 1:
        return [*anchor, matches.pop()]
    return anchor


def supports_detail(tx: Transaction, anchor: list[str], proposal: list[str]) -> bool:
    """Require independent evidence when a refinement names a specific venue."""
    return anchor[-1] not in _VENUE_CATEGORIES or detail_evidence_path(tx, anchor) == proposal
