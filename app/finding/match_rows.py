from fuzzy_match.algorithims import levenshtein


MAX_SHORT_NAME_LENGTH = 4
MIN_FUZZY_LENGTH = 5
MIN_FUZZY_SIMILARITY = 0.50


def first_fuzzy_similarity_pct(query, value):
    """Return the first qualifying word span's percentage, or None if none qualifies."""
    words = value.split()
    for start in range(len(words)):
        candidate = ""
        for end in range(start, len(words)):
            candidate += words[end]
            if len(candidate) * MIN_FUZZY_SIMILARITY > len(query):
                break
            if len(query) * MIN_FUZZY_SIMILARITY > len(candidate):
                continue
            similarity = levenshtein(query, candidate)
            if similarity >= MIN_FUZZY_SIMILARITY:
                return round(similarity * 100, 2)
    return None


def matching_columns(query, names):
    """Yield each matching field in configured order with its strongest method."""
    for column, (name, compact_name) in names.items():
        if query == compact_name:
            yield column, "EXACT", None
        elif query in compact_name:
            if len(query) > MAX_SHORT_NAME_LENGTH or query in name.split():
                yield column, "SUBSTRING", None
        elif len(query) >= MIN_FUZZY_LENGTH:
            similarity_pct = first_fuzzy_similarity_pct(query, name)
            if similarity_pct is not None:
                yield column, "FUZZY", similarity_pct


def record_key(row, id_column, row_number):
    value = row.get(id_column)
    if value is None or not str(value).strip():
        # Finding also accepts standalone inputs with missing identifiers.
        return ("row", row_number)
    return str(value)


def matching_engagement_fields(query, suppliers, engagement_id_column):
    if not query:
        return
    for supplier_number, (supplier, names) in enumerate(suppliers):
        for column, method, similarity_pct in matching_columns(query, names):
            engagement_key = record_key(supplier, engagement_id_column, supplier_number)
            yield engagement_key, supplier, column, method, similarity_pct


def find_matches(incidents, suppliers, incident_id_column, engagement_id_column, supplier_headers=None):
    """With engagement headers, yield full output rows including fuzzy similarity and status."""
    for incident_number, (incident, name) in enumerate(incidents):
        query = name.replace(" ", "")
        incident_key = record_key(incident, incident_id_column, incident_number)
        matched = False
        fields = matching_engagement_fields(query, suppliers, engagement_id_column)
        for engagement_key, supplier, column, method, similarity_pct in fields:
            matched = True
            row = [*incident.values(), *supplier.values(), name, column, method, supplier[column]]
            if supplier_headers is not None:
                row.extend((similarity_pct, "MATCHED"))
            yield incident_key, engagement_key, method, row
        if not matched and supplier_headers is not None:
            status = "NO_MATCH" if name else "INVALID_NAME"
            empty_engagement = [""] * len(supplier_headers)
            row = [*incident.values(), *empty_engagement, name, "", "", "", None, status]
            yield incident_key, None, status, row
