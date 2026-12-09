WORDS_TO_REMOVE = {
    # Common words in supplier names
    "a", "an", "and", "of", "on", "the",
    "holding", "holdings", "llm", "partners", "solution", "solutions",
    "vendor", "global", "bureau", "group", "service", "services", "insurance",
    "success factors", "marketing cloud",

    # Legal terms and company suffixes
    "company", "corp", "corporation", "inc", "incorporated",
    "limited", "llc", "llp", "ltd", "plc",
}

LEGAL_NAME_ENDINGS = {
    "gmbh", "sarl", "ltda",
    "pte ltd", "pty ltd", "pvt ltd", "sdn bhd", "sendirian berhad",
    "pteltd", "ptyltd", "pvtltd", "sdnbhd", "sendirianberhad",
}

SPECIAL_CHARACTERS = [
    ";", ",", ":", "؛", "،",
    "(", ")", "[", "]", "{", "}",
    "-", "–", "—", "_",
    "/", "\\", "|",
    '"', "“", "”",
]


def remove_symbols(name):
    name = name.replace(".", "").replace("&", " and ")
    for symbol in SPECIAL_CHARACTERS:
        name = name.replace(symbol, " ")
    return name


def remove_words(name):
    tokens = name.split()
    words = []
    index = 0
    while index < len(tokens):
        if index + 1 < len(tokens) and f"{tokens[index]} {tokens[index + 1]}" in WORDS_TO_REMOVE:
            index += 2
            continue
        words.append(tokens[index])
        index += 1

    if len(words) >= 2:
        if " ".join(words[-2:]) in LEGAL_NAME_ENDINGS:
            base = words[:-2]
        elif words[-1] in LEGAL_NAME_ENDINGS:
            base = words[:-1]
        else:
            base = words
        if base is not words and any(word not in WORDS_TO_REMOVE and any(c.isalnum() for c in word) for word in base):
            words = base

    kept_words = []
    for word in words:
        if word in WORDS_TO_REMOVE:
            continue
        kept_words.append(word)
    return " ".join(kept_words)


def clean_name(value):
    """Clean a supplier name from either source and keep word boundaries."""
    if value is None:
        return ""
    name = str(value).lower()
    name = remove_symbols(name)
    return remove_words(name)
