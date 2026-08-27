"""
pipeline.py — Project Pantry Audit main pipeline.
Fetches product data, cleans it, engineers features, joins with warehouse
log, scales, and saves the final dataset.
"""

import csv
import re
import requests


def fetch_products():
    """Fetch breakfast cereal products from the Open Food Facts API."""
    url = "https://world.openfoodfacts.org/api/v2/search"
    params = {
        "categories_tags_en": "breakfast-cereals",
        "page_size": 100,
        "fields": "code,product_name,brands,quantity,categories_tags_en,countries_tags,ingredients_text,nutrition_grades,nutriments"
    }
    headers = {
        "User-Agent": "DEPI-YourName/1.0 (your_email@example.com)"  # <-- غيّري ده
    }
    try:
        response = requests.get(url, params=params, headers=headers)
        response.raise_for_status()
        payload = response.json()
        return payload["products"]
    except requests.exceptions.RequestException as e:
        print("Failed to fetch products:", e)
        return []


def fetch_daily_value_sugar():
    """Scrape the FDA daily value for sugar (grams) from sugar.org."""
    try:
        page = requests.get(
            "https://www.sugar.org/blog/making-sense-of-added-sugars-on-the-new-nutrition-facts-label/",
            headers={"User-Agent": "DEPI-YourName/1.0 (your_email@example.com)"}  # <-- غيّري ده
        )
        text = page.text
        anchor = "the Daily Value is "
        idx = text.find(anchor)
        remaining = text[idx + len(anchor):]
        words = remaining.split()
        first_word = words[0].strip(".,")
        return float(first_word)
    except (requests.exceptions.RequestException, ValueError, IndexError) as e:
        print("Failed to fetch daily value, using fallback:", e)
        return None


def filter_valid_products(products):
    """Keep only products that have a usable sugars_100g value."""
    valid_products = []
    for product in products:
        nutriments = product.get("nutriments", {})
        sugar = nutriments.get("sugars_100g")
        if sugar is not None and isinstance(sugar, (int, float)):
            valid_products.append(product)
    return valid_products


def parse_quantity_grams(quantity_str):
    """Extract a numeric gram value from a free-text quantity field."""
    if not quantity_str or not isinstance(quantity_str, str):
        return None
    quantity_str = quantity_str.lower().strip()

    if re.search(r"\d+\s*x\s*\d+", quantity_str):
        return None

    match = re.search(r"(\d+(?:\.\d+)?)", quantity_str)
    if not match:
        return None

    try:
        number = float(match.group(1))
    except (ValueError, TypeError):
        return None

    if "kg" in quantity_str:
        return number * 1000.0
    return number


def build_cleaned_records(valid_products):
    """Build cleaned records with parsed quantity, sugar, fiber, and protein."""
    cleaned_products = []
    for product in valid_products:
        raw_name = product.get("product_name")
        clean_name = raw_name.strip() if raw_name and str(raw_name).strip() != "" else "Unknown"

        raw_brand = product.get("brands")
        clean_brand = raw_brand.strip() if raw_brand and str(raw_brand).strip() != "" else "Unknown"

        qty_grams = parse_quantity_grams(product.get("quantity"))
        nutriments = product.get("nutriments", {})

        sugar_val = float(nutriments.get("sugars_100g", 0.0))

        fiber_raw = nutriments.get("fiber_100g")
        fiber_val = float(fiber_raw) if fiber_raw is not None and isinstance(fiber_raw, (int, float)) else None

        protein_raw = nutriments.get("proteins_100g")
        protein_val = float(protein_raw) if protein_raw is not None and isinstance(protein_raw, (int, float)) else None

        clean_record = {
            "code": str(product.get("code", "")),
            "product_name": clean_name,
            "brands": clean_brand,
            "quantity_grams": qty_grams,
            "sugars_100g": sugar_val,
            "fiber_100g": fiber_val,
            "proteins_100g": protein_val,
            "ingredients_text": product.get("ingredients_text", ""),
            "nutrition_grades": product.get("nutrition_grades", "")
        }
        cleaned_products.append(clean_record)
    return cleaned_products


def impute_missing_values(cleaned_products):
    """Fill missing fiber_100g and proteins_100g with the cohort mean."""
    fiber_present = [p["fiber_100g"] for p in cleaned_products if p["fiber_100g"] is not None]
    protein_present = [p["proteins_100g"] for p in cleaned_products if p["proteins_100g"] is not None]

    mean_fiber = sum(fiber_present) / len(fiber_present) if fiber_present else 0.0
    mean_protein = sum(protein_present) / len(protein_present) if protein_present else 0.0

    for p in cleaned_products:
        if p["fiber_100g"] is None:
            p["fiber_100g"] = round(mean_fiber, 2)
        if p["proteins_100g"] is None:
            p["proteins_100g"] = round(mean_protein, 2)
    return cleaned_products


def add_sugar_features(cleaned_products, daily_value_sugar_g):
    """Add sugar_pct_dv, sugar_tier, and high_sugar_flag columns."""
    for product in cleaned_products:
        sugar_pct_dv = (product["sugars_100g"] / daily_value_sugar_g) * 100.0
        product["sugar_pct_dv"] = round(sugar_pct_dv, 2)

        if sugar_pct_dv < 5.0:
            product["sugar_tier"] = "low"
        elif sugar_pct_dv < 20.0:
            product["sugar_tier"] = "moderate"
        else:
            product["sugar_tier"] = "high"

        product["high_sugar_flag"] = 1 if product["sugar_tier"] == "high" else 0
    return cleaned_products


def join_with_warehouse_log(cleaned_products, log_path="data/raw/warehouse_scan_log.csv"):
    """Join cleaned products with warehouse shelf/sales data by barcode."""
    scan_log_dict = {}
    with open(log_path, mode="r", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        for row in reader:
            scan_log_dict[str(row["barcode"])] = row

    joined_products = []
    for product in cleaned_products:
        barcode = str(product.get("code"))
        match_row = scan_log_dict.get(barcode)
        if match_row:
            product["shelf_location"] = match_row.get("shelf_location")
            try:
                product["units_sold_last_month"] = int(match_row.get("units_sold_last_month"))
            except (ValueError, TypeError):
                product["units_sold_last_month"] = None
        else:
            product["shelf_location"] = None
            product["units_sold_last_month"] = None
        joined_products.append(product)
    return joined_products


def scale_sugar_pct(joined_products):
    """Apply min-max scaling to sugar_pct_dv."""
    sugar_pcts = [product["sugar_pct_dv"] for product in joined_products]
    min_sugar_pct = min(sugar_pcts)
    max_sugar_pct = max(sugar_pcts)

    for product in joined_products:
        if max_sugar_pct != min_sugar_pct:
            scaled_val = (product["sugar_pct_dv"] - min_sugar_pct) / (max_sugar_pct - min_sugar_pct)
        else:
            scaled_val = 0.0
        product["sugar_pct_dv_scaled"] = round(scaled_val, 4)
    return joined_products


def print_validation_check(joined_products):
    """Print the percentage of high_sugar_flag == 1 products per nutrition grade."""
    grade_counts = {}
    high_sugar_counts = {}
    for product in joined_products:
        grade = str(product.get("nutrition_grades", "")).lower().strip()
        if not grade:
            grade = "unknown"
        grade_counts[grade] = grade_counts.get(grade, 0) + 1
        if product.get("high_sugar_flag") == 1:
            high_sugar_counts[grade] = high_sugar_counts.get(grade, 0) + 1

    print("--- Validation Check: High Sugar % per Nutrition Grade ---")
    for grade in sorted(grade_counts.keys()):
        total = grade_counts[grade]
        high_count = high_sugar_counts.get(grade, 0)
        pct = (high_count / total) * 100
        print(f"Grade '{grade.upper()}': {high_count}/{total} high sugar ({pct:.1f}%)")


def save_clean_data(joined_products, output_path="data/processed/clean_data.csv"):
    """Write the final cleaned, joined, scaled records to a CSV file."""
    fieldnames = list(joined_products[0].keys())
    with open(output_path, mode="w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(joined_products)
    print(f"\nPipeline completed successfully! Saved {len(joined_products)} rows to '{output_path}'.")


def run_pipeline():
    """Run the full Project Pantry Audit pipeline end to end."""
    products = fetch_products()
    if not products:
        print("No products fetched, stopping.")
        return

    daily_value_sugar_g = fetch_daily_value_sugar()
    if daily_value_sugar_g is None:
        daily_value_sugar_g = 50.0  # fallback documented in README

    valid_products = filter_valid_products(products)
    cleaned_products = build_cleaned_records(valid_products)
    cleaned_products = impute_missing_values(cleaned_products)
    cleaned_products = add_sugar_features(cleaned_products, daily_value_sugar_g)
    joined_products = join_with_warehouse_log(cleaned_products)
    joined_products = scale_sugar_pct(joined_products)
    print_validation_check(joined_products)
    save_clean_data(joined_products)


if __name__ == "__main__":
    run_pipeline()