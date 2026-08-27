# Project Pantry Audit

## Objectives
Build a tool to check breakfast cereals and flag the ones with high sugar.
The flag is based on FDA daily value for sugar (50g).

## Target
high_sugar_flag = 1 if (sugars_100g / 50) >= 0.20 else 0

## Features
- sugars_100g
- fat_100g  
- fiber_100g
- salt_100g
- energy-kcal_100g
- nutrition_grades
- quantity_grams
- brands

## ROI
If X% of products are flagged as high sugar, we review the supplier.
This helps improve shelf health and customer trust.

## Data Sources
1. Open Food Facts API - product data
2. sugar.org - FDA daily value for sugar (scraped with requests)
3. warehouse_scan_log.csv - synthetic data for shelf location and sales
## Web Scrape Note
I scraped the daily value (50g) from sugar.org using requests.
I used string search to find "The Daily Value is " and parsed the number.

## Project Structure
pantry_project/
- README.md
- notebooks/exploration.ipynb
- src/pipeline.py
- src/generate_pantry_log.py
- data/raw/extracted_ids.txt
- data/raw/warehouse_scan_log.csv
- data/processed/clean_data.csv

## How to Run
1. Run the API call in exploration.ipynb to get barcodes
2. Run generate_pantry_log.py to make the warehouse log
3. Run pipeline.py to clean and process data
4. Check clean_data.csv for results

## Author
Alaa - DEPI Data Engineering