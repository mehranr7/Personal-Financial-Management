from app.taxonomy import (
    DIGITAL, DINING, ELECTRONICS, FITNESS, GROCERIES, INSURANCE,
    RENT, TRANSPORT, TRAVEL, canonical_path, saved_spending_path,
)


def test_old_checkpoint_labels_translate_into_personal_spending_groups():
    assert canonical_path(["Expenses", "07 Transport", "Local public transport"]) == [
        "Expenses", TRANSPORT, "Local public transport",
    ]
    assert canonical_path(["Expenses", "07 Travel", "Ground Travel", "Intercity Bus"]) == [
        "Expenses", TRAVEL, "Intercity travel",
    ]
    assert canonical_path(["Expenses", "01 Food and non-alcoholic beverages", "Groceries", "ALDI"]) == [
        "Expenses", GROCERIES, "Supermarkets", "ALDI",
    ]
    assert canonical_path(["Expenses", "11 Dining", "Café", "Café Example"]) == [
        "Expenses", DINING, "Cafes", "Café Example",
    ]
    assert canonical_path(["Expenses", "04 Housing, water, electricity, gas and other fuels", "Miete"]) == ["Expenses", RENT]
    assert canonical_path(["Expenses", "06 Health", "Sports Nutrition"]) == ["Expenses", FITNESS, "Sports Nutrition"]
    assert canonical_path(["Expenses", "09 Leisure and culture", "Music Streaming"]) == ["Expenses", DIGITAL, "Music Streaming"]
    assert canonical_path(["Expenses", "08 Information and communication", "Electronics"]) == ["Expenses", ELECTRONICS]
    assert canonical_path(["Expenses", "12 Insurance", "Insurance Premiums"]) == ["Expenses", INSURANCE]
    assert canonical_path(["Expenses", "Invented Root", "Detail"]) is None
    assert canonical_path(["Income", "Salary"]) == ["Income", "Salary"]
    assert saved_spending_path(["Legacy", "University Meals"]) == ["Expenses", DINING, "University Dining"]
