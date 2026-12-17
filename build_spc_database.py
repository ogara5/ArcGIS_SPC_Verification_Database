# Author: Caleb O'Gara
# Date: 12/16/2026
# Email: ogara@iastate.edu
# Project: SPC Outlook Verification Database
# Overview:
#   Downloads archived SPC Day 1 1200 UTC categorical outlooks and
#   daily tornado, wind, and hail reports, then stores them as feature
#   classes in a project-local ArcGIS file geodatabase.
#
# IMPORTANT:
#   Run this script with the ArcGIS Pro Python environment.
#   Start with a short date range to test the workflow before processing
#   the full year. The source CSV and GeoJSON files are downnloaded when
#   running the script.

import arcpy
import csv
import datetime
import logging
import os
import requests
import zipfile
import matplotlib

from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import Polygon, Patch
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable, get_cmap
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar
from matplotlib.font_manager import FontProperties

# ---------------------------------------------------------------------
# USER SETTINGS
# ---------------------------------------------------------------------

# Use the directory containing this script as the project directory.
# This allows the project to run from a downloaded GitHub repository.
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

# Verification date range
START_DATE = datetime.date(2025, 1, 1)
END_DATE = datetime.date(2025, 12, 31)

# SPC outlook settings
OUTLOOK_ISSUE = "1200"
REQUEST_TIMEOUT = 60

# Database settings
REBUILD_DATABASE = False
GDB_NAME = "SPC_Verification.gdb"
GDB_PATH = os.path.join(PROJECT_DIR, GDB_NAME)

# Import log and project directories
IMPORT_LOG_NAME = "Import_Log"
IMPORT_LOG_PATH = os.path.join(GDB_PATH, IMPORT_LOG_NAME)

RAW_DIR = os.path.join(PROJECT_DIR, "Raw_Data")
OUTLOOK_DIR = os.path.join(RAW_DIR, "Outlooks")
OUTLOOK_ARCHIVE_DIR = os.path.join(OUTLOOK_DIR, "Archives")
OUTLOOK_EXTRACT_DIR = os.path.join(OUTLOOK_DIR, "Extracted")

REPORT_DIR = os.path.join(RAW_DIR, "Reports")
BOUNDARY_DIR = os.path.join(RAW_DIR, "Boundaries")

LOG_DIR = os.path.join(PROJECT_DIR, "Logs")
LOG_PATH = os.path.join(LOG_DIR, "database_build.log")
OUTPUT_DIR = os.path.join(PROJECT_DIR, "Outputs")

# Coordinate systems
SPATIAL_REFERENCE = arcpy.SpatialReference(4326)
SR_5070 = arcpy.SpatialReference(5070)

# Geodatabase output locations
GRID_STATE_JOIN = os.path.join(GDB_PATH, "Grid_State_Join")

DAILY_VERIFICATION = os.path.join(
    GDB_PATH, "Daily_Verification"
)

VERIFICATION_STATS = os.path.join(
    GDB_PATH, "Verification_Statistics"
)

DAILY_DENSITY = os.path.join(
    GDB_PATH, "Daily_Report_Density"
)

SUMMARY_TABLE = os.path.join(
    GDB_PATH, "Report_Density_Summary"
)

STATES_ALL = os.path.join(
    GDB_PATH, "US_States_TIGER2025"
)

CONUS_STATES = os.path.join(
    GDB_PATH, "CONUS_States"
)

# Storm report types
REPORT_TYPES = {
    "torn": "Tornado",
    "wind": "Wind",
    "hail": "Hail"
}

# SPC categorical outlook product
OUTLOOK_PRODUCTS = {
    "cat": "OUTLOOK"
}

# Store observed grid cells by verification date and hazard
OBSERVED_EVENTS = {}
REPORT_COUNTS = {}
POPULATED_DATES = set()

# Geodatabase feature class destinations
TARGET_FEATURE_CLASSES = {
    "OUTLOOK": os.path.join(GDB_PATH, "SPC_Outlooks"),
    "TORNADO": os.path.join(GDB_PATH, "Tornado_Reports"),
    "WIND": os.path.join(GDB_PATH, "Wind_Reports"),
    "HAIL": os.path.join(GDB_PATH, "Hail_Reports")
}

# ---------------------------------------------------------------------
# VERIFICATION GRID PATHS
# ---------------------------------------------------------------------

PROJECTED_STATES = os.path.join(
    GDB_PATH, "CONUS_States_5070"
)

CONUS_BOUNDARY = os.path.join(
    GDB_PATH, "CONUS_Boundary"
)

FULL_FISHNET = os.path.join(
    GDB_PATH, "Verification_Fishnet_All"
)

VERIFICATION_GRID = os.path.join(
    GDB_PATH, "Verification_Grid"
)

GRID_SIZE = 80000  # 80 km, in meters

# ---------------------------------------------------------------------
# CENSUS REGION DEFINITIONS
# ---------------------------------------------------------------------

CENSUS_REGIONS = {
    "Northeast": [
        "CT", "ME", "MA", "NH", "RI", "VT", "NJ", "NY", "PA"
    ],
    "Midwest": [
        "IL", "IN", "MI", "OH", "WI", "IA",
        "KS", "MN", "MO", "NE", "ND", "SD"
    ],
    "South": [
        "DE", "DC", "FL", "GA", "MD", "NC", "SC", "VA",
        "WV", "AL", "KY", "MS", "TN", "AR", "LA", "OK", "TX"
    ],
    "West": [
        "AZ", "CO", "ID", "MT", "NV", "NM", "UT",
        "WY", "CA", "OR", "WA"
    ]
}

# Create state abbreviation -> region lookup
STATE_TO_REGION = {
    state: region
    for region, states in CENSUS_REGIONS.items()
    for state in states
}

# ---------------------------------------------------------------------
# PROJECT SETUP AND DATABASE FUNCTIONS
# ---------------------------------------------------------------------

def create_project_folders():
    """Create the raw-data and log folders if they do not already exist."""

    folders = [
        RAW_DIR,
        OUTLOOK_DIR,
        OUTLOOK_ARCHIVE_DIR,
        OUTLOOK_EXTRACT_DIR,
        REPORT_DIR,
        BOUNDARY_DIR,
        LOG_DIR,
        OUTPUT_DIR
    ]

    for folder in folders:
        os.makedirs(folder, exist_ok=True)


def create_file_geodatabase():
    """Create the output file geodatabase, optionally rebuilding it."""

    # Ensure the project directory exists.
    os.makedirs(PROJECT_DIR, exist_ok=True)

    # Delete the existing geodatabase if rebuilding.
    if REBUILD_DATABASE and arcpy.Exists(GDB_PATH):
        arcpy.management.Delete(GDB_PATH)
        logging.info("Deleted existing geodatabase: %s", GDB_PATH)

    # Create the geodatabase if it does not exist.
    if not arcpy.Exists(GDB_PATH):
        result = arcpy.management.CreateFileGDB(
            PROJECT_DIR,
            GDB_NAME
        )
        logging.info("Created file geodatabase: %s", GDB_PATH)

    # Verify that the geodatabase actually exists.
    if not arcpy.Exists(GDB_PATH):
        raise RuntimeError(
            "File geodatabase creation failed.\n"
            f"Expected location: {GDB_PATH}\n"
            f"Geoprocessing messages: {result.getMessages()}"
        )

    print(f"Geodatabase ready: {GDB_PATH}")

    return GDB_PATH

def create_import_log():
    """Create a table that records the status of every imported dataset."""

    if not arcpy.Exists(IMPORT_LOG_PATH):
        result = arcpy.management.CreateTable(GDB_PATH, IMPORT_LOG_NAME)

        fields = [
            ("DATA_DATE", "TEXT", 10),
            ("DATASET", "TEXT", 20),
            ("STATUS", "TEXT", 15),
            ("FEATURES", "LONG", None),
            ("SOURCE_URL", "TEXT", 255),
            ("NOTES", "TEXT", 255)
        ]

        for field_name, field_type, field_length in fields:
            if field_type == "TEXT":
                result = arcpy.management.AddField(
                    IMPORT_LOG_PATH,
                    field_name,
                    field_type,
                    None,
                    None,
                    field_length
                )
            else:
                result = arcpy.management.AddField(
                    IMPORT_LOG_PATH,
                    field_name,
                    field_type
                )


def load_completed_imports():
    """Return date/dataset pairs already loaded or confirmed empty."""

    completed = set()
    fields = ["DATA_DATE", "DATASET", "STATUS"]

    with arcpy.da.SearchCursor(IMPORT_LOG_PATH, fields) as cursor:
        for row in cursor:
            data_date, dataset, status = row

            if status in ["LOADED", "EMPTY"]:
                completed.add((data_date, dataset))

    return completed


def record_import(data_date, dataset, status, feature_count, source_url, notes=""):
    """Write one processing result to the geodatabase import log."""

    fields = [
        "DATA_DATE",
        "DATASET",
        "STATUS",
        "FEATURES",
        "SOURCE_URL",
        "NOTES"
    ]

    values = [
        data_date.strftime("%Y-%m-%d"),
        dataset,
        status,
        feature_count,
        source_url[:255],
        str(notes)[:255]
    ]

    with arcpy.da.InsertCursor(IMPORT_LOG_PATH, fields) as cursor:
        cursor.insertRow(values)

    logging.info(
        "%s | %s | %s | %s features | %s",
        data_date,
        dataset,
        status,
        feature_count,
        notes
    )

def add_metadata_fields(feature_class, data_date, data_type, source_url, issue=""):
    """Add consistent source/date fields to a temporary feature class."""

    metadata_fields = [
        ("DATA_DATE", "TEXT", 10),
        ("DATA_TYPE", "TEXT", 12),
        ("ISSUE", "TEXT", 4),
        ("SOURCE_URL", "TEXT", 255)
    ]

    existing_fields = {field.name.upper() for field in arcpy.ListFields(feature_class)}

    for field_name, field_type, field_length in metadata_fields:
        if field_name not in existing_fields:
            result = arcpy.management.AddField(
                feature_class,
                field_name,
                field_type,
                None,
                None,
                field_length
            )

    update_fields = ["DATA_DATE", "DATA_TYPE", "ISSUE", "SOURCE_URL"]
    metadata_values = [
        data_date.strftime("%Y-%m-%d"),
        data_type,
        issue,
        source_url[:255]
    ]

    with arcpy.da.UpdateCursor(feature_class, update_fields) as cursor:
        for row in cursor:
            row = metadata_values.copy()
            cursor.updateRow(row)

def save_to_master_feature_class(input_features, target_features):
    """Create a master feature class or append new features to it."""

    if not arcpy.Exists(target_features):
        result = arcpy.management.CopyFeatures(input_features, target_features)
    else:
        result = arcpy.management.Append(
            [input_features],
            target_features,
            "NO_TEST"
        )

    return result

# ---------------------------------------------------------------------
# DATA DOWNLOAD FUNCTIONS
# ---------------------------------------------------------------------

def download_file(url, local_path):
    """Download a source file, retaining a local copy for reproducibility."""

    if os.path.isfile(local_path) and os.path.getsize(local_path) > 0:
        return "CACHED"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Referer": "https://www.spc.noaa.gov/"
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=REQUEST_TIMEOUT
    )

    if response.status_code == 404:
        return "NOT_FOUND"

    response.raise_for_status()

    content_start = response.content[:200].lstrip().lower()

    if (
        content_start.startswith(b"<!doctype html")
        or content_start.startswith(b"<html")
    ):
        raise ValueError(
            "The server returned an HTML page instead of the requested data file."
        )

    if not response.content:
        raise ValueError("The server returned an empty response.")

    os.makedirs(os.path.dirname(local_path), exist_ok=True)

    temporary_path = local_path + ".part"

    try:
        with open(temporary_path, "wb") as output_file:
            output_file.write(response.content)

        os.replace(temporary_path, local_path)

    except Exception:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)

        raise

    return "DOWNLOADED"

def build_outlook_url(data_date):
    """Build the archived SPC Day 1 outlook shapefile ZIP URL."""

    date_string = data_date.strftime("%Y%m%d")

    return (
        "https://www.spc.noaa.gov/products/outlook/archive/"
        f"{data_date.year}/day1otlk_{date_string}_{OUTLOOK_ISSUE}-shp.zip"
    )

def build_report_url(data_date, report_code):
    """Build the archived SPC hazard-specific storm report CSV URL."""

    date_string = data_date.strftime("%y%m%d")

    return (
        "https://www.spc.noaa.gov/climo/reports/"
        f"{date_string}_rpts_filtered_{report_code}.csv"
    )

def get_csv_coordinate_fields(csv_path):
    """Find longitude and latitude columns in a storm report CSV file."""

    with open(csv_path, "r", newline="", encoding="utf-8-sig") as input_file:
        reader = csv.reader(input_file)
        headers = next(reader, None)

    if not headers:
        raise ValueError("The CSV file is empty or does not contain a header row.")

    header_lookup = {header.strip().lower(): header for header in headers}

    longitude_candidates = ["lon", "longitude"]
    latitude_candidates = ["lat", "latitude"]

    longitude_field = None
    latitude_field = None

    for candidate in longitude_candidates:
        if candidate in header_lookup:
            longitude_field = header_lookup[candidate]
            break

    for candidate in latitude_candidates:
        if candidate in header_lookup:
            latitude_field = header_lookup[candidate]
            break

    if longitude_field is None or latitude_field is None:
        raise ValueError(
            "Could not find longitude/latitude columns. "
            f"CSV headers found: {headers}"
        )

    return longitude_field, latitude_field

# ---------------------------------------------------------------------
# DATE NORMALIZATION UTILITY
# ---------------------------------------------------------------------

def normalize_date(date_value):
    """
    Normalize date values into Python datetime.date objects.

    Supports:
        - datetime.datetime objects
        - datetime.date objects
        - ISO date strings (YYYY-MM-DD)
        - ISO datetime strings (YYYY-MM-DD HH:MM:SS)

    Returns:
        datetime.date
    """

    if isinstance(date_value, datetime.datetime):
        return date_value.date()

    if isinstance(date_value, datetime.date):
        return date_value

    if isinstance(date_value, str):

        date_value = date_value.strip()

        if not date_value:
            raise ValueError("Cannot normalize an empty date string.")

        try:
            return datetime.datetime.fromisoformat(
                date_value.replace("Z", "+00:00")
            ).date()

        except ValueError:
            raise ValueError(
                f"Unsupported date format: {date_value}"
            )

    else:
        raise TypeError(
            f"Unsupported date type: {type(date_value).__name__}"
        )

# ---------------------------------------------------------------------
# OUTLOOK PROCESSING
# ---------------------------------------------------------------------

def extract_outlook_archive(archive_path, extract_dir):
    """Validate and extract an SPC outlook ZIP archive."""

    os.makedirs(extract_dir, exist_ok=True)

    # Required shapefile components.
    required_extensions = [".shp", ".shx", ".dbf"]

    expected_stems = [
        f"day1otlk_{os.path.basename(extract_dir)}_{OUTLOOK_ISSUE}_{product}".lower()
        for product in OUTLOOK_PRODUCTS
    ]

    extracted_files = set()

    for root, dirs, files in os.walk(extract_dir):
        extracted_files.update(filename.lower() for filename in files)

    all_components_present = all(
        f"{stem}{extension}" in extracted_files
        for stem in expected_stems
        for extension in required_extensions
    )

    if all_components_present:
        return "CACHED"

    # Validate the ZIP archive before extracting.
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:

            bad_file = archive.testzip()

            if bad_file is not None:
                raise ValueError(
                    f"Corrupt file in ZIP archive: {bad_file}"
                )

            archive.extractall(extract_dir)

    except (zipfile.BadZipFile, zipfile.LargeZipFile):
        # Remove corrupt cached archives so the next run can redownload.
        if os.path.exists(archive_path):
            os.remove(archive_path)

        raise

    return "EXTRACTED"

def remove_existing_date_features(target_features, data_date):
    """Remove previously imported features for a date before reimporting."""

    if not arcpy.Exists(target_features):
        return

    field_names = {
        field.name.upper()
        for field in arcpy.ListFields(target_features)
    }

    if "DATA_DATE" not in field_names:
        return

    date_string = data_date.strftime("%Y-%m-%d")
    date_field = arcpy.AddFieldDelimiters(
        target_features, "DATA_DATE"
    )

    where_clause = f"{date_field} = '{date_string}'"
    layer_name = "date_cleanup_layer"

    try:
        if arcpy.Exists(layer_name):
            arcpy.management.Delete(layer_name)

        arcpy.management.MakeFeatureLayer(
            target_features, layer_name, where_clause
        )

        matching_count = int(
            arcpy.management.GetCount(layer_name)[0]
        )

        if matching_count > 0:
            arcpy.management.DeleteRows(layer_name)

            logging.info(
                "Removed %s existing features for %s from %s",
                matching_count, date_string, target_features
            )

    finally:
        if arcpy.Exists(layer_name):
            arcpy.management.Delete(layer_name)

def process_outlook(data_date, completed_imports):
    """Download and import the SPC Day 1 categorical outlook."""

    date_string = data_date.strftime("%Y%m%d")
    source_url = build_outlook_url(data_date)

    archive_name = f"day1otlk_{date_string}_{OUTLOOK_ISSUE}-shp.zip"
    archive_path = os.path.join(OUTLOOK_ARCHIVE_DIR, archive_name)

    extract_dir = os.path.join(OUTLOOK_EXTRACT_DIR, date_string)

    # -------------------------------------------------------------
    # DOWNLOAD AND EXTRACT ARCHIVE
    # -------------------------------------------------------------

    # Skip downloading if the categorical outlook is already processed.
    if all(
        (data_date.strftime("%Y-%m-%d"), dataset_name) in completed_imports
        for dataset_name in OUTLOOK_PRODUCTS.values()
    ):
        return

    try:
        download_status = download_file(source_url, archive_path)

        if download_status == "NOT_FOUND":
            for dataset_name in OUTLOOK_PRODUCTS.values():
                date_key = (data_date.strftime("%Y-%m-%d"), dataset_name)

                if date_key not in completed_imports:
                    record_import(
                        data_date,
                        dataset_name,
                        "NOT_FOUND",
                        0,
                        source_url,
                        "SPC outlook ZIP archive returned HTTP 404"
                    )

            return

        extraction_status = extract_outlook_archive(
            archive_path,
            extract_dir
        )

    except Exception as error:
        for dataset_name in OUTLOOK_PRODUCTS.values():
            date_key = (data_date.strftime("%Y-%m-%d"), dataset_name)

            if date_key not in completed_imports:
                record_import(
                    data_date,
                    dataset_name,
                    "ERROR",
                    0,
                    source_url,
                    str(error)
                )

        print(f"ERROR outlook archive {data_date}: {error}")
        return

    # -------------------------------------------------------------
    # PROCESS CATEGORICAL OUTLOOK PRODUCT
    # -------------------------------------------------------------

    for product, dataset_name in OUTLOOK_PRODUCTS.items():

        date_key = (data_date.strftime("%Y-%m-%d"), dataset_name)

        if date_key in completed_imports:
            continue

        target_features = TARGET_FEATURE_CLASSES[dataset_name]

        temporary_features = os.path.join(
            GDB_PATH,
            f"tmp_{dataset_name.lower()}_{date_string}"
        )

        # Expected SPC shapefile name.
        expected_name = (
            f"day1otlk_{date_string}_{OUTLOOK_ISSUE}_{product}.shp"
        )

        try:
            # Find the shapefile in the extracted archive.
            shapefile_path = None

            for root, dirs, files in os.walk(extract_dir):
                if expected_name in files:
                    shapefile_path = os.path.join(root, expected_name)
                    break

            if shapefile_path is None:
                record_import(
                    data_date,
                    dataset_name,
                    "NOT_FOUND",
                    0,
                    source_url,
                    f"Shapefile missing from archive: {expected_name}"
                )

                print(f"MISSING {dataset_name} {data_date}: {expected_name}")
                continue

            # Remove any leftover temporary feature class.
            if arcpy.Exists(temporary_features):
                result = arcpy.management.Delete(temporary_features)

            # Convert shapefile into a geodatabase feature class.
            result = arcpy.management.CopyFeatures(
                shapefile_path,
                temporary_features
            )

            if not arcpy.Exists(temporary_features):
                raise RuntimeError(
                    "CopyFeatures completed but the temporary feature class "
                    "does not exist. Check the source shapefile and geoprocessing messages."
                )

            feature_count = int(
                arcpy.management.GetCount(temporary_features)[0]
            )

            if feature_count == 0:
                record_import(
                    data_date,
                    dataset_name,
                    "EMPTY",
                    0,
                    source_url,
                    "Shapefile contained no features"
                )

                completed_imports.add(date_key)
                print(f"EMPTY {dataset_name} {data_date}")
                continue

            # Confirm that the imported geometry is polygonal.
            if arcpy.Describe(temporary_features).shapeType != "Polygon":
                raise ValueError(
                    f"Expected polygon geometry for {dataset_name}"
                )

            # Add consistent database metadata.
            add_metadata_fields(
                temporary_features,
                data_date,
                product.upper(),
                source_url,
                OUTLOOK_ISSUE
            )

            # Save to the appropriate master feature class.
            # Remove any incomplete prior import for this date.
            remove_existing_date_features(
                target_features,
                data_date
            )

            # Save to the appropriate master feature class.
            result = save_to_master_feature_class(
                temporary_features,
                target_features
            )       

            record_import(
                data_date,
                dataset_name,
                "LOADED",
                feature_count,
                source_url,
                f"{download_status}; {extraction_status}"
            )

            completed_imports.add(date_key)

        except Exception as error:
            record_import(
                data_date,
                dataset_name,
                "ERROR",
                0,
                source_url,
                str(error)
            )

            print(f"ERROR {dataset_name} {data_date}: {error}")

        finally:
            if arcpy.Exists(temporary_features):
                result = arcpy.management.Delete(temporary_features)

# ---------------------------------------------------------------------
# STORM REPORT PROCESSING
# ---------------------------------------------------------------------

def process_reports(data_date, report_code, hazard_name, completed_imports):
    """Download one hazard's CSV and convert its Lon/Lat values to points."""

    dataset_name = hazard_name.upper()
    date_key = (data_date.strftime("%Y-%m-%d"), dataset_name)
    source_url = build_report_url(data_date, report_code)

    hazard_folder = os.path.join(REPORT_DIR, hazard_name)
    os.makedirs(hazard_folder, exist_ok=True)

    local_name = data_date.strftime("%y%m%d") + f"_rpts_filtered_{report_code}.csv"
    local_path = os.path.join(hazard_folder, local_name)
    temporary_features = os.path.join(
        GDB_PATH,
        "tmp_" + report_code + "_" + data_date.strftime("%Y%m%d")
    )
    target_features = TARGET_FEATURE_CLASSES[dataset_name]

    if date_key in completed_imports:
        return

    try:
        download_status = download_file(source_url, local_path)

        if download_status == "NOT_FOUND":
            record_import(data_date, dataset_name, "NOT_FOUND", 0, source_url, "Source file returned HTTP 404")
            return
        
        if os.path.getsize(local_path) == 0:
            raise ValueError("Downloaded CSV file is empty and contains no header.")

        longitude_field, latitude_field = get_csv_coordinate_fields(local_path)
        
        # Check whether the CSV contains any actual report records
        with open(local_path, "r", newline="", encoding="utf-8-sig") as input_file:
            reader = csv.DictReader(input_file)
            first_record = next(reader, None)
            
        if first_record is None:
            record_import(
                data_date,
                dataset_name,
                "EMPTY",
                0,
                source_url,
                "CSV contained headers but no report records"
            )
            
            completed_imports.add(date_key)
            print(f"EMPTY {hazard_name} {data_date}: no reports")
            return

        if arcpy.Exists(temporary_features):
            result = arcpy.management.Delete(temporary_features)

        result = arcpy.management.XYTableToPoint(
            local_path,
            temporary_features,
            longitude_field,
            latitude_field,
            "",
            SPATIAL_REFERENCE
        )

        result = arcpy.management.GetCount(temporary_features)
        feature_count = int(result[0])

        if feature_count == 0:
            record_import(data_date, dataset_name, "EMPTY", 0, source_url, "CSV contained no point records")
            completed_imports.add(date_key)
            print(f"EMPTY {hazard_name} {data_date}: no point records")
            return

        add_metadata_fields(
            temporary_features,
            data_date,
            dataset_name,
            source_url
        )

        # Remove any incomplete prior import for this date.
        remove_existing_date_features(
            target_features,
            data_date
        )

        # Save to the appropriate master feature class.
        result = save_to_master_feature_class(
            temporary_features,
            target_features
        )

        record_import(
            data_date,
            dataset_name,
            "LOADED",
            feature_count,
            source_url,
            download_status
        )

    except Exception as error:
        record_import(
            data_date, 
            dataset_name, 
            "ERROR", 
            0, 
            source_url, 
            str(error)
        )
        print(f"ERROR {hazard_name} {data_date}: {error}")

    finally:
        if arcpy.Exists(temporary_features):
            result = arcpy.management.Delete(temporary_features)

# ---------------------------------------------------------------------
# DOWNLOAD AND PREPARE STATE BOUNDARIES
# ---------------------------------------------------------------------

def prepare_state_boundaries():

    print("\nDOWNLOADING AND PREPARING STATE BOUNDARIES")
    print("=" * 55)

    # Official Census Bureau download
    STATE_URL = (
        "https://www2.census.gov/geo/tiger/TIGER2025/"
        "STATE/tl_2025_us_state.zip"
    )

    ZIP_PATH = os.path.join(
        BOUNDARY_DIR,
        "tl_2025_us_state.zip"
    )

    EXTRACT_DIR = os.path.join(
        BOUNDARY_DIR,
        "Extracted"
    )

    # --------------------------------------------------
    # CREATE DIRECTORIES
    # --------------------------------------------------

    os.makedirs(BOUNDARY_DIR, exist_ok=True)
    os.makedirs(EXTRACT_DIR, exist_ok=True)

    # --------------------------------------------------
    # DOWNLOAD ARCHIVE
    # --------------------------------------------------

    download_status = download_file(STATE_URL, ZIP_PATH)

    if download_status == "NOT_FOUND":
        raise FileNotFoundError(
            f"Census boundary archive not found: {STATE_URL}"
        )

    elif download_status == "DOWNLOADED":
        print("Boundary archive downloaded.")

    elif download_status == "CACHED":
        print("Boundary archive already downloaded.")

    # --------------------------------------------------
    # VALIDATE AND EXTRACT ARCHIVE
    # --------------------------------------------------

    state_shp = os.path.join(
        EXTRACT_DIR,
        "tl_2025_us_state.shp"
    )

    required_files = [
        state_shp,
        state_shp.replace(".shp", ".shx"),
        state_shp.replace(".shp", ".dbf"),
        state_shp.replace(".shp", ".prj")
    ]

    if all(os.path.isfile(path) for path in required_files):
        print("Boundary shapefile already extracted.")

    else:
        with zipfile.ZipFile(ZIP_PATH, "r") as archive:
            bad_file = archive.testzip()

            if bad_file is not None:
                raise ValueError(f"Corrupt ZIP file: {bad_file}")

            archive.extractall(EXTRACT_DIR)

        print("Archive extracted.")

    # --------------------------------------------------
    # LOCATE SHAPEFILE
    # --------------------------------------------------

    STATE_SHP = os.path.join(
        EXTRACT_DIR,
        "tl_2025_us_state.shp"
    )

    if not os.path.exists(STATE_SHP):
        raise FileNotFoundError(
            f"State shapefile not found: {STATE_SHP}"
        )

    # --------------------------------------------------
    # REMOVE PREVIOUS OUTPUTS
    # --------------------------------------------------

    for output in [STATES_ALL, CONUS_STATES]:

        if arcpy.Exists(output):
            arcpy.management.Delete(output)

    # --------------------------------------------------
    # IMPORT ALL STATE BOUNDARIES
    # --------------------------------------------------

    arcpy.management.CopyFeatures(
        STATE_SHP,
        STATES_ALL
    )

    # --------------------------------------------------
    # SELECT CONTIGUOUS 48 STATES AND DC
    # --------------------------------------------------

    state_layer = "states_selection"

    try:
        result = arcpy.management.MakeFeatureLayer(
            STATES_ALL,
            state_layer
        )

        where_clause = (
            "STUSPS NOT IN "
            "('AK', 'HI', 'PR', 'AS', 'GU', 'MP', 'VI')"
        )

        result = arcpy.management.SelectLayerByAttribute(
            state_layer,
            "NEW_SELECTION",
            where_clause
        )

        result = arcpy.management.CopyFeatures(
            state_layer,
            CONUS_STATES
        )

    finally:
        if arcpy.Exists(state_layer):
            arcpy.management.Delete(state_layer)

    # --------------------------------------------------
    # DISPLAY RESULTS
    # --------------------------------------------------

    state_count = int(
        arcpy.management.GetCount(CONUS_STATES)[0]
    )

    print(
        f"\nState boundaries prepared: {state_count} states/DC"
    )

# ---------------------------------------------------------------------
# CREATE PERMANENT 80-KM VERIFICATION GRID
# ---------------------------------------------------------------------

def create_verification_grid():

    # Remove previous grid and boundary outputs

    for fc in [
        VERIFICATION_GRID,
        FULL_FISHNET,
        CONUS_BOUNDARY,
        PROJECTED_STATES
    ]:
        if arcpy.Exists(fc):
            arcpy.management.Delete(fc)

    # -----------------------------------------------------------------
    # 1. PROJECT STATE BOUNDARIES
    # -----------------------------------------------------------------

    print("Projecting state boundaries...")

    arcpy.management.Project(
        CONUS_STATES,
        PROJECTED_STATES,
        SR_5070
    )

    # -----------------------------------------------------------------
    # 2. DISSOLVE STATES INTO ONE CONUS BOUNDARY
    # -----------------------------------------------------------------

    print("Dissolving state boundaries...")

    arcpy.management.Dissolve(
        PROJECTED_STATES,
        CONUS_BOUNDARY,
        multi_part="MULTI_PART"
    )

    # -----------------------------------------------------------------
    # 3. CALCULATE A FIXED, SNAPPED GRID EXTENT
    # -----------------------------------------------------------------

    extent = arcpy.Describe(CONUS_BOUNDARY).extent

    # Snap lower-left and upper-right coordinates
    # to multiples of 80,000 meters.

    origin_x = int(extent.XMin // GRID_SIZE) * GRID_SIZE
    origin_y = int(extent.YMin // GRID_SIZE) * GRID_SIZE

    corner_x = int(-(-extent.XMax // GRID_SIZE)) * GRID_SIZE
    corner_y = int(-(-extent.YMax // GRID_SIZE)) * GRID_SIZE

    # Ensure the fishnet is created in EPSG:5070
    arcpy.env.outputCoordinateSystem = SR_5070

    # -----------------------------------------------------------------
    # 4. GENERATE FULL FISHNET
    # -----------------------------------------------------------------

    print("\nCreating 80-km fishnet...")

    arcpy.management.CreateFishnet(
        out_feature_class=FULL_FISHNET,
        origin_coord=f"{origin_x} {origin_y}",
        y_axis_coord=f"{origin_x} {origin_y + 1}",
        cell_width=GRID_SIZE,
        cell_height=GRID_SIZE,
        number_rows=0,
        number_columns=0,
        corner_coord=f"{corner_x} {corner_y}",
        labels="NO_LABELS",
        template="",
        geometry_type="POLYGON"
    )

    # -----------------------------------------------------------------
    # 5. RETAIN CELLS WHOSE CENTERS FALL WITHIN CONUS
    # -----------------------------------------------------------------

    print("Selecting grid cells within CONUS...")

    fishnet_layer = "fishnet_layer"

    arcpy.management.MakeFeatureLayer(
        FULL_FISHNET,
        fishnet_layer
    )

    arcpy.management.SelectLayerByLocation(
        fishnet_layer,
        "HAVE_THEIR_CENTER_IN",
        CONUS_BOUNDARY
    )

    arcpy.management.CopyFeatures(
        fishnet_layer,
        VERIFICATION_GRID
    )

    arcpy.management.Delete(fishnet_layer)

    # -----------------------------------------------------------------
    # 6. ADD PERMANENT GRID IDENTIFIERS AND CENTROID COORDINATES
    # -----------------------------------------------------------------

    arcpy.management.AddField(
        VERIFICATION_GRID,
        "CELL_ID",
        "LONG"
    )

    arcpy.management.AddField(
        VERIFICATION_GRID,
        "CENTROID_X",
        "DOUBLE"
    )

    arcpy.management.AddField(
        VERIFICATION_GRID,
        "CENTROID_Y",
        "DOUBLE"
    )

    # Use the ObjectID as the cell identifier for this grid build.
    # CELL_ID is retained in downstream verification tables.

    with arcpy.da.UpdateCursor(
        VERIFICATION_GRID,
        ["OID@", "CELL_ID", "CENTROID_X", "CENTROID_Y", "SHAPE@TRUECENTROID"]
    ) as cursor:

        for row in cursor:

            centroid = row[4]

            row[1] = row[0]
            row[2] = centroid[0]
            row[3] = centroid[1]

            cursor.updateRow(row)

    # -----------------------------------------------------------------
    # 7. REPORT RESULTS
    # -----------------------------------------------------------------

    print("\nVERIFICATION GRID CREATED")
    print("--------------------------------")
    print(
        f"Grid cells: "
        f"{arcpy.management.GetCount(VERIFICATION_GRID)[0]}"
    )
    print(f"Cell dimensions: {GRID_SIZE / 1000:.0f} km x {GRID_SIZE / 1000:.0f} km")
    print("Coordinate system: NAD 1983 Contiguous USA Albers (EPSG:5070)")

    # Verify output coordinate systems
    for fc in [FULL_FISHNET, VERIFICATION_GRID]:

        desc = arcpy.Describe(fc)

        print(
            f"{os.path.basename(fc)}: "
            f"{desc.spatialReference.name} "
            f"(WKID: {desc.spatialReference.factoryCode})"
        )

        if desc.spatialReference.factoryCode != 5070:
            raise ValueError(
                f"{fc} does not have the expected EPSG:5070 coordinate system."
            )

# ---------------------------------------------------------------------
# ASSIGN GRID CELLS TO STATES AND REGIONS
# ---------------------------------------------------------------------

def assign_grid_states_and_regions():

    # Remove previous temporary output, if present.
    if arcpy.Exists(GRID_STATE_JOIN):
        arcpy.management.Delete(GRID_STATE_JOIN)

    print("Joining grid cells to state boundaries...")
    # DIAGNOSTIC: CHECK INPUT FEATURE CLASSES

    # Explicitly use the verification grid's coordinate system
    arcpy.env.outputCoordinateSystem = (
        arcpy.Describe(VERIFICATION_GRID).spatialReference
    )

    print(f"Spatial Join output: {GRID_STATE_JOIN}")

    arcpy.analysis.SpatialJoin(
        target_features=VERIFICATION_GRID,
        join_features=PROJECTED_STATES,
        out_feature_class=GRID_STATE_JOIN,
        join_operation="JOIN_ONE_TO_ONE",
        join_type="KEEP_ALL",
        match_option="HAVE_THEIR_CENTER_IN"
    )

    # -----------------------------------------------------------------
    # 1. CHECK STATE SPATIAL JOIN RESULTS
    # -----------------------------------------------------------------

    total_cells = int(
        arcpy.management.GetCount(GRID_STATE_JOIN)[0]
    )

    grid_state_layer = "grid_state_check"

    arcpy.management.MakeFeatureLayer(
        GRID_STATE_JOIN,
        grid_state_layer
    )

    if not arcpy.Exists(grid_state_layer):
        raise RuntimeError(
            "Failed to create temporary grid state layer."
        )

    arcpy.management.SelectLayerByAttribute(
        grid_state_layer,
        "NEW_SELECTION",
        "Join_Count = 0"
    )

    unmatched_cells = int(
        arcpy.management.GetCount(grid_state_layer)[0]
    )

    print("\nSTATE SPATIAL JOIN RESULTS")
    print("--------------------------------")
    print(f"Total grid cells: {total_cells}")
    print(f"Unmatched cells: {unmatched_cells}")
    print(f"Matched cells: {total_cells - unmatched_cells}")

    if unmatched_cells > 0:
        raise ValueError(
            f"{unmatched_cells} grid cells could not be assigned to a state."
        )

    # -----------------------------------------------------------------
    # 2. ADD STATE AND REGION ATTRIBUTES
    # -----------------------------------------------------------------

    # Add fields if they don't already exist
    existing_fields = {
        field.name.upper()
        for field in arcpy.ListFields(VERIFICATION_GRID)
    }

    fields_to_add = [
        ("STATE", "TEXT", 2),
        ("STATE_NAME", "TEXT", 50),
        ("REGION", "TEXT", 12)
    ]

    for field_name, field_type, field_length in fields_to_add:

        if field_name not in existing_fields:

            arcpy.management.AddField(
                VERIFICATION_GRID,
                field_name,
                field_type,
                field_length=field_length
            )

    # Build lookup from spatial join using CELL_ID
    state_lookup = {}

    with arcpy.da.SearchCursor(
        GRID_STATE_JOIN,
        ["CELL_ID", "STUSPS", "NAME"]
    ) as cursor:

        for cell_id, state_abbr, state_name in cursor:

            if state_abbr not in STATE_TO_REGION:
                raise ValueError(
                    f"Unexpected or unassigned state abbreviation: {state_abbr}"
                )

            state_lookup[cell_id] = (
                state_abbr,
                state_name,
                STATE_TO_REGION[state_abbr]
            )

    if len(state_lookup) != total_cells:
        raise ValueError(
            "State lookup does not contain one entry for every grid cell."
        )

    # Update permanent grid
    with arcpy.da.UpdateCursor(
        VERIFICATION_GRID,
        ["CELL_ID", "STATE", "STATE_NAME", "REGION"]
    ) as cursor:

        for row in cursor:

            row[1], row[2], row[3] = state_lookup[row[0]]

            cursor.updateRow(row)

    # Clean up temporary layer
    if arcpy.Exists(grid_state_layer):
        arcpy.management.Delete(grid_state_layer)

    print("\nSTATE AND REGION ASSIGNMENT COMPLETE")
    print("--------------------------------")
    print(f"Grid cells updated: {len(state_lookup)}")
    print(f"States represented: {len(set(v[0] for v in state_lookup.values()))}")
    print(f"Regions represented: {len(set(v[2] for v in state_lookup.values()))}")

    # -----------------------------------------------------------------
    # 3. CHECK STATE COVERAGE
    # -----------------------------------------------------------------

    all_states = {
        row[0]
        for row in arcpy.da.SearchCursor(
            PROJECTED_STATES,
            ["STUSPS"]
        )
    }

    grid_states = {
        row[0]
        for row in arcpy.da.SearchCursor(
            VERIFICATION_GRID,
            ["STATE"]
        )
    }

    missing_states = sorted(all_states - grid_states)

    print("\nSTATE COVERAGE CHECK")
    print("--------------------------------")
    print(f"States/DC in boundary layer: {len(all_states)}")
    print(f"States represented in grid: {len(grid_states)}")
    print(f"States/DC without a grid-cell center: {missing_states}")

    # -----------------------------------------------------------------
    # 4. VERIFY CENSUS REGION ASSIGNMENTS
    # -----------------------------------------------------------------

    region_counts = {}

    with arcpy.da.SearchCursor(
        VERIFICATION_GRID,
        ["REGION"]
    ) as cursor:

        for (region,) in cursor:

            region_counts[region] = region_counts.get(region, 0) + 1


    print("\nCENSUS REGION ASSIGNMENT CHECK")
    print("--------------------------------")

    for region in ["Northeast", "Midwest", "South", "West"]:
        print(f"{region:12s}: {region_counts.get(region, 0):4d} grid cells")

    print("--------------------------------")
    print(f"Total cells: {sum(region_counts.values())}")

    expected_cells = int(
        arcpy.management.GetCount(VERIFICATION_GRID)[0]
    )

    print(f"Expected cells: {expected_cells}")


    # Check for missing or invalid region assignments
    invalid_regions = {
        region: count
        for region, count in region_counts.items()
        if region not in ["Northeast", "Midwest", "South", "West"]
    }

    if (
        sum(region_counts.values()) == expected_cells
        and not invalid_regions
        and len(region_counts) == 4
    ):

        print(
            "\nSUCCESS: All grid cells have valid Census region assignments."
        )

    else:

        raise ValueError(
            f"Invalid region assignments: {invalid_regions}"
        )

# ---------------------------------------------------------------------
# VALIDATE OUTLOOK AND REPORT DATE COVERAGE
# ---------------------------------------------------------------------

def validate_import_coverage():
    """
    Validate that all expected outlook and storm-report imports
    completed successfully or were confirmed empty.
    """

    # -------------------------------------------------------------
    # 1. DEFINE EXPECTED DATES AND DATASETS
    # -------------------------------------------------------------

    expected_outlook_dates = {
        (START_DATE + datetime.timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range((END_DATE - START_DATE).days + 1)
    }

    # Include the following day for the final 1200-1159 UTC period.
    expected_report_dates = expected_outlook_dates | {
        (END_DATE + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    }

    expected_outlook_datasets = set(OUTLOOK_PRODUCTS.values())

    expected_report_datasets = {
        hazard_name.upper()
        for hazard_name in REPORT_TYPES.values()
    }

    # -------------------------------------------------------------
    # 2. CHECK ACTUAL CATEGORICAL OUTLOOK DATE COVERAGE
    # -------------------------------------------------------------

    actual_outlook_dates = {
        row[0]
        for row in arcpy.da.SearchCursor(
            TARGET_FEATURE_CLASSES["OUTLOOK"],
            ["DATA_DATE"]
        )
        if row[0] is not None
    }

    missing_outlook_dates = (
        expected_outlook_dates - actual_outlook_dates
    )

    print("\nCATEGORICAL OUTLOOK DATE COVERAGE")
    print("--------------------------------")
    print(f"Available dates: {len(actual_outlook_dates)}")
    print(f"Missing dates: {sorted(missing_outlook_dates)}")

    # -------------------------------------------------------------
    # 3. READ IMPORT LOG
    # -------------------------------------------------------------

    # Keep the most recent import-log entry for each date/dataset.
    # This allows a later successful retry to supersede an earlier
    # ERROR or NOT_FOUND entry.

    if not arcpy.Exists(IMPORT_LOG_PATH):
        raise FileNotFoundError(
            f"Import log does not exist: {IMPORT_LOG_PATH}"
        )

    latest_imports = {}

    with arcpy.da.SearchCursor(
        IMPORT_LOG_PATH,
        ["OID@", "DATA_DATE", "DATASET", "STATUS", "NOTES"]
    ) as cursor:

        for oid, data_date, dataset, status, notes in cursor:

            if data_date is None or dataset is None:
                continue

            key = (data_date, dataset)

            if (
                key not in latest_imports
                or oid > latest_imports[key][0]
            ):
                latest_imports[key] = (
                    oid,
                    status,
                    notes
                )

    # -------------------------------------------------------------
    # 4. CHECK OUTLOOK IMPORT STATUS
    # -------------------------------------------------------------

    missing_outlook_imports = []
    failed_outlook_imports = []

    for data_date in sorted(expected_outlook_dates):

        for dataset in sorted(expected_outlook_datasets):

            key = (data_date, dataset)

            if key not in latest_imports:
                missing_outlook_imports.append(key)
                continue

            oid, status, notes = latest_imports[key]

            if status not in ("LOADED", "EMPTY"):
                failed_outlook_imports.append(
                    (data_date, dataset, status, notes)
                )

    # -------------------------------------------------------------
    # 5. CHECK STORM REPORT IMPORT STATUS
    # -------------------------------------------------------------

    missing_report_imports = []
    failed_report_imports = []

    for data_date in sorted(expected_report_dates):

        for dataset in sorted(expected_report_datasets):

            key = (data_date, dataset)

            if key not in latest_imports:
                missing_report_imports.append(key)
                continue

            oid, status, notes = latest_imports[key]

            if status not in ("LOADED", "EMPTY"):
                failed_report_imports.append(
                    (data_date, dataset, status, notes)
                )

    # -------------------------------------------------------------
    # 6. PRINT IMPORT STATUS RESULTS
    # -------------------------------------------------------------

    print("\nOUTLOOK IMPORT STATUS")
    print("--------------------------------")
    print(f"Expected imports: {len(expected_outlook_dates) * len(expected_outlook_datasets)}")
    print(f"Missing imports: {len(missing_outlook_imports)}")
    print(f"Failed imports: {len(failed_outlook_imports)}")

    if missing_outlook_imports:
        print("Missing outlook imports:")
        for item in missing_outlook_imports:
            print(f"  {item}")

    if failed_outlook_imports:
        print("Failed outlook imports:")
        for item in failed_outlook_imports:
            print(f"  {item}")

    print("\nSTORM REPORT IMPORT STATUS")
    print("--------------------------------")
    print(f"Expected imports: {len(expected_report_dates) * len(expected_report_datasets)}")
    print(f"Missing imports: {len(missing_report_imports)}")
    print(f"Failed imports: {len(failed_report_imports)}")

    if missing_report_imports:
        print("Missing report imports:")
        for item in missing_report_imports:
            print(f"  {item}")

    if failed_report_imports:
        print("Failed report imports:")
        for item in failed_report_imports:
            print(f"  {item}")

    # -------------------------------------------------------------
    # 7. FAIL IF ANY COVERAGE CHECKS FAILED
    # -------------------------------------------------------------

    qc_failed = (
        bool(missing_outlook_dates)
        or bool(missing_outlook_imports)
        or bool(failed_outlook_imports)
        or bool(missing_report_imports)
        or bool(failed_report_imports)
    )

    if qc_failed:
        raise RuntimeError(
            "IMPORT COVERAGE VALIDATION FAILED. "
            "Review the missing dates and failed imports above."
        )

    print("\nSUCCESS: All expected outlook and report imports passed validation.")

# ---------------------------------------------------------------------
# ASSIGN STORM REPORTS TO VERIFICATION GRID
# ---------------------------------------------------------------------

def assign_reports_to_grid():
    """
    Spatially join storm reports to the verification grid once per hazard.

    Creates:
        OBSERVED_EVENTS:
            Unique observed grid cells by outlook date and hazard.

        REPORT_COUNTS:
            Number of reports by outlook date, hazard, and grid cell.
    """

    global OBSERVED_EVENTS
    global REPORT_COUNTS

    hazards = ["TORNADO", "WIND", "HAIL"]

    # Initialize binary observed-event sets
    OBSERVED_EVENTS = {
        START_DATE + datetime.timedelta(days=i): {
            "TORNADO": set(),
            "WIND": set(),
            "HAIL": set()
        }
        for i in range((END_DATE - START_DATE).days + 1)
    }

    # Key: (outlook_date, hazard, cell_id)
    # Value: number of reports
    REPORT_COUNTS = {}

    print("\nASSIGNING STORM REPORTS TO VERIFICATION GRID")
    print("=" * 55)

    for hazard in hazards:

        report_fc = TARGET_FEATURE_CLASSES[hazard]

        joined_fc = os.path.join(
            GDB_PATH,
            f"tmp_{hazard}_Grid_Join"
        )

        if arcpy.Exists(joined_fc):
            arcpy.management.Delete(joined_fc)

        print(f"\nProcessing {hazard.lower()} reports...")

        try:

            # Spatially join reports to verification grid
            arcpy.analysis.SpatialJoin(
                target_features=report_fc,
                join_features=VERIFICATION_GRID,
                out_feature_class=joined_fc,
                join_operation="JOIN_ONE_TO_ONE",
                join_type="KEEP_COMMON",
                match_option="INTERSECT"
            )

            assigned_count = 0

            with arcpy.da.SearchCursor(
                joined_fc,
                ["CELL_ID", "DATA_DATE", "Time"]
            ) as cursor:

                for cell_id, data_date, report_time in cursor:

                    if data_date is None or report_time is None:
                        raise RuntimeError(
                            f"Null report date or time in {hazard} reports."
                        )

                    if cell_id is None:
                        raise RuntimeError(
                            f"Missing grid-cell assignment in {hazard} reports."
                        )

                    report_date = normalize_date(data_date)
                    report_time = int(report_time)

                    # Validate HHMM report time
                    if (
                        report_time < 0 or
                        report_time > 2359 or
                        report_time % 100 >= 60
                    ):
                        raise RuntimeError(
                            f"Invalid report time in {hazard} reports: "
                            f"{report_time}"
                        )

                    # Assign report to its 1200-1159 UTC outlook period
                    if report_time >= 1200:
                        outlook_date = report_date
                    else:
                        outlook_date = (
                            report_date - datetime.timedelta(days=1)
                        )

                    # Ignore reports outside the requested outlook dates
                    if outlook_date not in OBSERVED_EVENTS:
                        continue

                    # Count every report assigned to this cell
                    key = (outlook_date, hazard, cell_id)

                    REPORT_COUNTS[key] = (
                        REPORT_COUNTS.get(key, 0) + 1
                    )

                    # Store unique observed grid cells for binary verification
                    OBSERVED_EVENTS[outlook_date][hazard].add(cell_id)

                    assigned_count += 1

            observed_cell_days = sum(
                len(events[hazard])
                for events in OBSERVED_EVENTS.values()
            )

            print(
                f"  {hazard}: {assigned_count:,} reports assigned; "
                f"{observed_cell_days:,} grid cell-days with observations"
            )

        finally:

            if arcpy.Exists(joined_fc):
                arcpy.management.Delete(joined_fc)

    print("\nREPORT-TO-GRID ASSIGNMENT COMPLETE")
    print("--------------------------------")
    print(f"Report-count entries: {len(REPORT_COUNTS):,}")

# ---------------------------------------------------------------------
# ASSIGN CATEGORICAL SPC OUTLOOK RISK TO GRID CELLS
# ---------------------------------------------------------------------

# Input dataset
OUTLOOK_FC = TARGET_FEATURE_CLASSES["OUTLOOK"]

# Temporary datasets
GRID_CENTROIDS = os.path.join(
    GDB_PATH, "tmp_Grid_Centroids"
)

OUTLOOK_5070 = os.path.join(
    GDB_PATH, "tmp_Outlook_5070"
)

CENTROID_OUTLOOK_JOIN = os.path.join(
    GDB_PATH, "tmp_Centroid_Outlook_Join"
)

# Categorical risk ranking
RISK_RANK = {
    "NONE": 0,
    "TSTM": 1,
    "MRGL": 2,
    "SLGT": 3,
    "ENH": 4,
    "MDT": 5,
    "HIGH": 6
}

# ---------------------------------------------------------------------
# PREPARE CATEGORICAL OUTLOOK DATA FOR VERIFICATION
# ---------------------------------------------------------------------

def prepare_categorical_outlook_data():
    """
    Prepare reusable spatial datasets for categorical outlook verification.

    Args:
        None. Uses the global verification grid, outlook feature class,
        and spatial reference.

    Returns:
        None. Creates GRID_CENTROIDS and OUTLOOK_5070 in the project
        geodatabase.
    """
    print("\nPREPARING CATEGORICAL OUTLOOK DATA")
    print("=" * 55)

    # Remove outputs from a previous run
    for dataset in [GRID_CENTROIDS, OUTLOOK_5070]:
        if arcpy.Exists(dataset):
            result = arcpy.management.Delete(dataset)

    # -------------------------------------------------------------
    # 1. CREATE GRID CENTROID POINTS
    # -------------------------------------------------------------

    print("\nCreating grid centroid points...")

    result = arcpy.management.XYTableToPoint(
        in_table=VERIFICATION_GRID,
        out_feature_class=GRID_CENTROIDS,
        x_field="CENTROID_X",
        y_field="CENTROID_Y",
        coordinate_system=SR_5070
    )

    centroid_count = int(
        arcpy.management.GetCount(GRID_CENTROIDS)[0]
    )

    print(f"  Grid centroids created: {centroid_count:,}")

    # Confirm every verification cell has a centroid
    grid_count = int(
        arcpy.management.GetCount(VERIFICATION_GRID)[0]
    )

    if centroid_count != grid_count:
        raise RuntimeError(
            "Grid centroid count does not match verification grid count."
        )

    # -------------------------------------------------------------
    # 2. PROJECT THE COMPLETE OUTLOOK FEATURE CLASS
    # -------------------------------------------------------------

    print("\nProjecting complete categorical outlook feature class...")

    result = arcpy.management.Project(
        in_dataset=OUTLOOK_FC,
        out_dataset=OUTLOOK_5070,
        out_coor_system=SR_5070
    )

    outlook_count = int(
        arcpy.management.GetCount(OUTLOOK_5070)[0]
    )

    print(f"  Projected outlook features: {outlook_count:,}")

    print("\nCATEGORICAL OUTLOOK DATA PREPARATION COMPLETE")

    result = arcpy.management.AddIndex(
        OUTLOOK_5070,
        "DATA_DATE",
        "idx_outlook_date"
    )
# ---------------------------------------------------------------------
# ASSIGN CATEGORICAL OUTLOOK TO VERIFICATION GRID
# ---------------------------------------------------------------------

def assign_categorical_outlook(verification_date):
    """
    Assign the highest SPC categorical outlook risk to each
    verification grid cell based on its centroid.

    Args:
        verification_date (datetime.date):
            Date identifying the SPC Day 1 1200 UTC categorical outlook
            to assign.

    Returns:
        dict:
            Dictionary mapping CELL_ID to its assigned categorical
            risk label (NONE, TSTM, MRGL, SLGT, ENH, MDT, or HIGH).
    """

    date_string = verification_date.strftime("%Y-%m-%d")

    outlook_layer = "outlook_date_layer"

    # Initialize every grid cell as NONE
    cell_risk = {}

    with arcpy.da.SearchCursor(
        VERIFICATION_GRID,
        ["CELL_ID"]
    ) as cursor:

        for (cell_id,) in cursor:
            cell_risk[cell_id] = "NONE"

    print(f"\nProcessing categorical outlook for {date_string}...")

    try:

        # -------------------------------------------------------------
        # 1. SELECT THE OUTLOOK FOR THE VERIFICATION DATE
        # -------------------------------------------------------------

        if arcpy.Exists(outlook_layer):
            result = arcpy.management.Delete(outlook_layer)

        date_field = arcpy.AddFieldDelimiters(
            OUTLOOK_5070,
            "DATA_DATE"
        )

        where_clause = f"{date_field} = '{date_string}'"

        result = arcpy.management.MakeFeatureLayer(
            OUTLOOK_5070,
            outlook_layer,
            where_clause
        )

        outlook_count = int(
            arcpy.management.GetCount(outlook_layer)[0]
        )

        if outlook_count == 0:
            raise ValueError(
                f"No categorical outlook features found for {date_string}."
            )

        # -------------------------------------------------------------
        # 2. SPATIALLY JOIN CENTROIDS TO OUTLOOK POLYGONS
        # -------------------------------------------------------------

        if arcpy.Exists(CENTROID_OUTLOOK_JOIN):
            result = arcpy.management.Delete(CENTROID_OUTLOOK_JOIN)

        result = arcpy.analysis.SpatialJoin(
            target_features=GRID_CENTROIDS,
            join_features=outlook_layer,
            out_feature_class=CENTROID_OUTLOOK_JOIN,
            join_operation="JOIN_ONE_TO_MANY",
            join_type="KEEP_COMMON",
            match_option="INTERSECT"
        )

        # -------------------------------------------------------------
        # 3. ASSIGN THE HIGHEST RISK AT EACH CENTROID
        # -------------------------------------------------------------

        with arcpy.da.SearchCursor(
            CENTROID_OUTLOOK_JOIN,
            ["CELL_ID", "LABEL"]
        ) as cursor:

            for cell_id, label in cursor:

                if cell_id is None or label is None:
                    continue

                category = label.strip().upper()

                if category not in RISK_RANK:
                    print(
                        f"  WARNING: Unrecognized category: {category}"
                    )
                    continue

                if cell_id not in cell_risk:
                    raise ValueError(
                        f"Unexpected CELL_ID in spatial join: {cell_id}"
                    )

                # Retain the highest risk if multiple polygons overlap
                current_risk = cell_risk[cell_id]

                if RISK_RANK[category] > RISK_RANK[current_risk]:
                    cell_risk[cell_id] = category

    finally:

        # -------------------------------------------------------------
        # 5. CLEAN UP DAILY TEMPORARY DATASETS
        # -------------------------------------------------------------

        if arcpy.Exists(CENTROID_OUTLOOK_JOIN):
            arcpy.management.Delete(CENTROID_OUTLOOK_JOIN)

        if arcpy.Exists(outlook_layer):
            arcpy.management.Delete(outlook_layer)
    
    return cell_risk

# ---------------------------------------------------------------------
# 1. CREATE DAILY VERIFICATION TABLE
# ---------------------------------------------------------------------

def create_daily_verification_table():
    """
    Create the permanent daily verification table.

    The table is created once and populated incrementally
    for each outlook verification date.

    Args:
        None. Uses the global geodatabase path and table
        configuration.

    Returns:
        None. Creates the DAILY_VERIFICATION table in the
        project geodatabase and initializes POPULATED_DATES.
    """

    # Remove previous table if rebuilding the project
    if arcpy.Exists(DAILY_VERIFICATION):
        arcpy.management.Delete(DAILY_VERIFICATION)

    print("\nCREATING DAILY VERIFICATION TABLE")
    print("=" * 55)

    global POPULATED_DATES
    POPULATED_DATES = set()

    # Create empty table
    arcpy.management.CreateTable(
        GDB_PATH,
        "Daily_Verification"
    )

    # Define table fields
    table_fields = [
        ("CELL_ID", "LONG"),
        ("OUTLOOK_DATE", "DATE"),
        ("YEAR", "SHORT"),
        ("SEASON", "TEXT"),
        ("SEASON_YR", "SHORT"),
        ("STATE", "TEXT"),
        ("REGION", "TEXT"),
        ("CAT_RISK", "TEXT"),
        ("CAT_LEVEL", "SHORT"),
        ("SLGT_FCST", "SHORT"),
        ("TORN_OBS", "SHORT"),
        ("WIND_OBS", "SHORT"),
        ("HAIL_OBS", "SHORT"),
        ("ANY_OBS", "SHORT")
    ]

    # Add fields
    for field_name, field_type in table_fields:

        if field_type == "TEXT":

            field_length = 12

            if field_name == "STATE":
                field_length = 2

            elif field_name == "CAT_RISK":
                field_length = 5

            arcpy.management.AddField(
                DAILY_VERIFICATION,
                field_name,
                field_type,
                field_length=field_length
            )

        else:

            arcpy.management.AddField(
                DAILY_VERIFICATION,
                field_name,
                field_type
            )

# ---------------------------------------------------------------------
# 2. POPULATE DAILY VERIFICATION RECORDS
# ---------------------------------------------------------------------

def populate_daily_verification(verification_date, cell_risk):
    """
    Populate Daily_Verification for one outlook date.

    Combines:
        - Categorical outlook risk by grid cell
        - Binary observed storm reports by grid cell
        - State and Census region attributes

    Appends one record per verification grid cell.
    """

    # -------------------------------------------------------------
    # PREPARE DATE AND SEASON INFORMATION
    # -------------------------------------------------------------

    outlook_datetime = datetime.datetime.combine(
        verification_date,
        datetime.time.min
    )

    year = verification_date.year
    month = verification_date.month

    season, season_yr = get_season(verification_date)

    # -------------------------------------------------------------
    # RETRIEVE OBSERVED EVENTS FOR THIS VERIFICATION DATE
    # -------------------------------------------------------------

    if verification_date not in OBSERVED_EVENTS:
        raise ValueError(
            f"No observed-event data found for {verification_date}."
        )

    observed_events = OBSERVED_EVENTS[verification_date]

    # -------------------------------------------------------------
    # VERIFY CATEGORICAL OUTLOOK ASSIGNMENTS
    # -------------------------------------------------------------

    grid_count = int(
        arcpy.management.GetCount(VERIFICATION_GRID)[0]
    )

    if len(cell_risk) != grid_count:
        raise ValueError(
            f"Categorical outlook assignments ({len(cell_risk)}) "
            f"do not match grid-cell count ({grid_count})."
        )

    if not all(category in RISK_RANK for category in cell_risk.values()):
        raise ValueError(
            "Invalid categorical risk assignment detected."
        )

    # -------------------------------------------------------------
    # CHECK FOR DUPLICATE VERIFICATION DATES
    # -------------------------------------------------------------

    if verification_date in POPULATED_DATES:
        raise ValueError(
            f"Verification records already exist for {verification_date}."
        )

    # -------------------------------------------------------------
    # DEFINE INSERT FIELDS
    # -------------------------------------------------------------

    insert_fields = [
        "CELL_ID",
        "OUTLOOK_DATE",
        "YEAR",
        "SEASON",
        "SEASON_YR",
        "STATE",
        "REGION",
        "CAT_RISK",
        "CAT_LEVEL",
        "SLGT_FCST",
        "TORN_OBS",
        "WIND_OBS",
        "HAIL_OBS",
        "ANY_OBS"
    ]

    # -------------------------------------------------------------
    # POPULATE TABLE
    # -------------------------------------------------------------

    inserted_records = 0

    forecast_cells = 0
    tornado_cells = 0
    wind_cells = 0
    hail_cells = 0
    any_cells = 0

    # Track grid-cell IDs to verify complete coverage
    processed_cells = set()

    with arcpy.da.SearchCursor(
        VERIFICATION_GRID,
        [
            "CELL_ID",
            "STATE",
            "REGION"
        ]
    ) as search_cursor:

        with arcpy.da.InsertCursor(
            DAILY_VERIFICATION,
            insert_fields
        ) as insert_cursor:

            for cell_id, state, region in search_cursor:

                if cell_id in processed_cells:
                    raise ValueError(
                        f"Duplicate CELL_ID in verification grid: {cell_id}"
                    )

                processed_cells.add(cell_id)

                if cell_id not in cell_risk:
                    raise ValueError(
                        f"Missing categorical risk for CELL_ID {cell_id}."
                    )

                if state is None or region is None:
                    raise ValueError(
                        f"Missing STATE or REGION for CELL_ID {cell_id}."
                    )

                # -------------------------------------------------
                # CATEGORICAL FORECAST ASSIGNMENT
                # -------------------------------------------------

                category = cell_risk[cell_id]

                if category not in RISK_RANK:
                    raise ValueError(
                        f"Invalid risk category '{category}' "
                        f"for CELL_ID {cell_id}."
                    )

                cat_level = RISK_RANK[category]

                # Primary forecast threshold: SLGT or greater
                slgt_forecast = int(cat_level >= RISK_RANK["SLGT"])

                # -------------------------------------------------
                # BINARY OBSERVED-EVENT FLAGS
                # -------------------------------------------------

                torn_observed = int(
                    cell_id in observed_events["TORNADO"]
                )

                wind_observed = int(
                    cell_id in observed_events["WIND"]
                )

                hail_observed = int(
                    cell_id in observed_events["HAIL"]
                )

                # Any-severe observation:
                # Each grid cell is counted only once.
                any_observed = int(
                    torn_observed == 1 or
                    wind_observed == 1 or
                    hail_observed == 1
                )

                # -------------------------------------------------
                # INSERT RECORD
                # -------------------------------------------------

                insert_cursor.insertRow([
                    cell_id,
                    outlook_datetime,
                    year,
                    season,
                    season_yr,
                    state,
                    region,
                    category,
                    cat_level,
                    slgt_forecast,
                    torn_observed,
                    wind_observed,
                    hail_observed,
                    any_observed
                ])

                inserted_records += 1

                # Update summary counters
                forecast_cells += slgt_forecast
                tornado_cells += torn_observed
                wind_cells += wind_observed
                hail_cells += hail_observed
                any_cells += any_observed

    # -------------------------------------------------------------
    # QUALITY CONTROL
    # -------------------------------------------------------------

    expected_records = len(cell_risk)

    if inserted_records != expected_records:
        raise RuntimeError(
            f"Daily verification record count ({inserted_records:,}) "
            f"does not match expected grid size ({expected_records:,})."
        )

    if processed_cells != set(cell_risk):
        raise RuntimeError(
            "The grid-cell IDs in the categorical outlook assignments "
            "do not match the verification grid."
        )

    print(
        f"  Daily verification complete: "
        f"{inserted_records:,}/{expected_records:,} cells"
    )

    POPULATED_DATES.add(verification_date)

# ---------------------------------------------------------------------
# CATEGORICAL VERIFICATION STATISTICS
# CONUS + REGION + STATE
# MONTHLY + SEASONAL + ANNUAL
# ---------------------------------------------------------------------

# ---------------------------------------------------------------------
# VERIFICATION STATISTICS SETTINGS
# ---------------------------------------------------------------------

HAZARDS = {
    "ANY": "ANY_OBS",
    "TORNADO": "TORN_OBS",
    "WIND": "WIND_OBS",
    "HAIL": "HAIL_OBS"
}

THRESHOLDS = {
    "MRGL+": 2,
    "SLGT+": 3,
    "ENH+": 4,
    "MDT+": 5,
    "HIGH": 6
}

# ---------------------------------------------------------------------
# HELPER FUNCTIONS
# ---------------------------------------------------------------------

def get_season(date_value):
    """Return the meteorological season and season year."""

    month = date_value.month
    year = date_value.year

    if month in [12, 1, 2]:
        season = "DJF"
        season_year = year + 1 if month == 12 else year

    elif month in [3, 4, 5]:
        season = "MAM"
        season_year = year

    elif month in [6, 7, 8]:
        season = "JJA"
        season_year = year

    else:
        season = "SON"
        season_year = year

    return season, season_year


def calculate_scores(hits, false_alarms, misses):
    """Calculate standard categorical verification metrics."""

    pod = (
        hits / (hits + misses)
        if hits + misses > 0 else None
    )

    far = (
        false_alarms / (hits + false_alarms)
        if hits + false_alarms > 0 else None
    )

    csi = (
        hits / (hits + false_alarms + misses)
        if hits + false_alarms + misses > 0 else None
    )

    bias = (
        (hits + false_alarms) / (hits + misses)
        if hits + misses > 0 else None
    )

    return pod, far, csi, bias


def format_score(value):
    """Format a verification score for terminal output."""

    return (
        f"{value:.3f}"
        if value is not None else "N/A"
    )


def calculate_verification_statistics():

    """Calculate monthly, seasonal, and annual verification statistics."""

    print("\nCALCULATING VERIFICATION STATISTICS")
    print("=" * 70)

    # --------------------------------------------------
    # 1. VALIDATE DAILY VERIFICATION RECORDS
    # --------------------------------------------------

    print("\nReading daily verification records...")

    grid_count = int(
        arcpy.management.GetCount(VERIFICATION_GRID)[0]
    )

    if grid_count == 0:
        raise RuntimeError(
            "Verification grid contains no cells."
        )

    read_fields = [
        "CELL_ID",
        "OUTLOOK_DATE",
        "STATE",
        "REGION",
        "CAT_LEVEL",
        "ANY_OBS",
        "TORN_OBS",
        "WIND_OBS",
        "HAIL_OBS"
    ]

    # Store the number of unique cells represented
    # on each outlook date.
    date_cells = {}

    # Store the accumulated contingency counts.
    #
    # Key:
    # (geographic_level, geographic_name,
    #  period_type, period, hazard, threshold)

    contingency = {}

    total_cell_days = 0

    with arcpy.da.SearchCursor(
        DAILY_VERIFICATION,
        read_fields
    ) as cursor:

        for row in cursor:

            (
                cell_id,
                outlook_date,
                state,
                region,
                cat_level,
                any_obs,
                tornado_obs,
                wind_obs,
                hail_obs
            ) = row

            # ------------------------------------------
            # Validate individual records
            # ------------------------------------------

            if outlook_date is None:
                raise ValueError(
                    f"Cell {cell_id} has a null outlook date."
                )

            if cell_id is None:
                raise ValueError(
                    "A daily verification record has a null CELL_ID."
                )

            outlook_date = normalize_date(outlook_date)

            if outlook_date not in date_cells:
                date_cells[outlook_date] = set()

            if cell_id in date_cells[outlook_date]:
                raise ValueError(
                    f"Duplicate CELL_ID {cell_id} "
                    f"for {outlook_date}."
                )

            date_cells[outlook_date].add(cell_id)

            if state is None or region is None:
                raise ValueError(
                    f"Cell {cell_id} has missing geographic information."
                )

            if cat_level is None:
                raise ValueError(
                    f"Cell {cell_id} has a null CAT_LEVEL."
                )

            cat_level = int(cat_level)

            if cat_level not in range(7):
                raise ValueError(
                    f"Invalid CAT_LEVEL {cat_level} "
                    f"for cell {cell_id}."
                )

            # ------------------------------------------
            # Validate observed hazard flags
            # ------------------------------------------

            observations = {
                "ANY": any_obs,
                "TORNADO": tornado_obs,
                "WIND": wind_obs,
                "HAIL": hail_obs
            }

            for hazard, observed in observations.items():

                if observed not in [0, 1]:
                    raise ValueError(
                        f"Invalid {hazard} observation flag "
                        f"for cell {cell_id} on {outlook_date}: "
                        f"{observed}"
                    )

                observations[hazard] = int(observed)

            # ANY_OBS must represent the union of
            # tornado, wind, and hail observations.
            expected_any = int(
                observations["TORNADO"] == 1
                or observations["WIND"] == 1
                or observations["HAIL"] == 1
            )

            if observations["ANY"] != expected_any:
                raise ValueError(
                    f"ANY_OBS mismatch for cell {cell_id} "
                    f"on {outlook_date}."
                )


            # ------------------------------------------
            # Define required verification groupings
            # ------------------------------------------

            season, season_year = get_season(outlook_date)

            periods = [
                ("SEASONAL", f"{season} {season_year}"),
                ("ANNUAL", str(outlook_date.year))
            ]

            geographic_scopes = [
                ("CONUS", "CONUS"),
                ("STATE", str(state))
            ]

            # ------------------------------------------
            # Accumulate ANY hazard / SLGT+ statistics
            # ------------------------------------------

            observed = observations["ANY"]
            forecast = int(
                cat_level >= THRESHOLDS["SLGT+"]
            )

            for geo_level, geo_name in geographic_scopes:

                for period_type, period in periods:

                    # Only retain CONUS seasonal and
                    # state annual statistics.
                    if (
                        (geo_level == "CONUS" and period_type == "SEASONAL")
                        or
                        (geo_level == "STATE" and period_type == "ANNUAL")
                    ):

                        key = (
                            geo_level,
                            geo_name,
                            period_type,
                            period
                        )

                        if key not in contingency:
                            contingency[key] = {
                                "H": 0,
                                "FA": 0,
                                "M": 0,
                                "CN": 0,
                                "DATES": set()
                            }

                        counts = contingency[key]
                        counts["DATES"].add(outlook_date)

                        if forecast == 1 and observed == 1:
                            counts["H"] += 1

                        elif forecast == 1 and observed == 0:
                            counts["FA"] += 1

                        elif forecast == 0 and observed == 1:
                            counts["M"] += 1

                        else:
                            counts["CN"] += 1

            total_cell_days += 1

    # --------------------------------------------------
    # 2. VALIDATE DATE AND GRID-CELL COVERAGE
    # --------------------------------------------------

    expected_dates = {
        START_DATE + datetime.timedelta(days=i)
        for i in range((END_DATE - START_DATE).days + 1)
    }

    actual_dates = set(date_cells)

    missing_dates = expected_dates - actual_dates
    unexpected_dates = actual_dates - expected_dates

    if missing_dates:
        raise RuntimeError(
            f"Missing daily verification dates: "
            f"{sorted(missing_dates)}"
        )

    if unexpected_dates:
        raise RuntimeError(
            f"Unexpected daily verification dates: "
            f"{sorted(unexpected_dates)}"
        )

    for date_value, cell_ids in date_cells.items():

        if len(cell_ids) != grid_count:
            raise RuntimeError(
                f"{date_value} contains {len(cell_ids):,} "
                f"unique grid cells; expected {grid_count:,}."
            )

    expected_cell_days = grid_count * len(expected_dates)

    if total_cell_days != expected_cell_days:
        raise RuntimeError(
            f"Expected {expected_cell_days:,} cell-day records, "
            f"but found {total_cell_days:,}."
        )

    print(f"  Outlook dates analyzed: {len(actual_dates):,}")
    print(f"  Grid cells per date: {grid_count:,}")
    print(f"  Grid-cell-days analyzed: {total_cell_days:,}")
    print(f"  Verification statistics groups: {len(contingency):,}")
    
    # --------------------------------------------------
    # 3. CREATE VERIFICATION STATISTICS TABLE
    # --------------------------------------------------

    if arcpy.Exists(VERIFICATION_STATS):
        arcpy.management.Delete(VERIFICATION_STATS)

    result = arcpy.management.CreateTable(
        GDB_PATH,
        "Verification_Statistics"
    )

    stat_fields = [
        ("GEO_LEVEL", "TEXT", 8),
        ("GEO_NAME", "TEXT", 20),
        ("PERIOD_TYPE", "TEXT", 8),
        ("PERIOD", "TEXT", 12),
        ("START_DATE", "DATE", None),
        ("END_DATE", "DATE", None),
        ("DAYS_INCLUDED", "LONG", None),
        ("CELL_DAYS", "LONG", None),
        ("HITS", "LONG", None),
        ("FALSE_ALARMS", "LONG", None),
        ("MISSES", "LONG", None),
        ("CORRECT_NEG", "LONG", None),
        ("POD", "DOUBLE", None),
        ("FAR", "DOUBLE", None),
        ("CSI", "DOUBLE", None),
        ("BIAS", "DOUBLE", None)
    ]

    for field_name, field_type, field_length in stat_fields:

        if field_type == "TEXT":

            arcpy.management.AddField(
                VERIFICATION_STATS,
                field_name,
                field_type,
                field_length=field_length
            )

        else:

            arcpy.management.AddField(
                VERIFICATION_STATS,
                field_name,
                field_type
            )

    # --------------------------------------------------
    # 4. WRITE RESULTS
    # --------------------------------------------------

    insert_fields = [
        field[0]
        for field in stat_fields
    ]

    inserted = 0

    with arcpy.da.InsertCursor(
        VERIFICATION_STATS,
        insert_fields
    ) as cursor:

        for key, counts in contingency.items():

            (
                geo_level,
                geo_name,
                period_type,
                period
            ) = key

            hits = counts["H"]
            false_alarms = counts["FA"]
            misses = counts["M"]
            correct_negatives = counts["CN"]

            pod, far, csi, bias = calculate_scores(
                hits,
                false_alarms,
                misses
            )

            cell_days = (
                hits +
                false_alarms +
                misses +
                correct_negatives
            )

            dates = counts["DATES"]

            start_date = min(dates)
            end_date = max(dates)

            start_datetime = datetime.datetime.combine(
                start_date,
                datetime.time.min
            )

            end_datetime = datetime.datetime.combine(
                end_date,
                datetime.time.min
            )

            cursor.insertRow([
                geo_level,
                geo_name,
                period_type,
                period,
                start_datetime,
                end_datetime,
                len(dates),
                cell_days,
                hits,
                false_alarms,
                misses,
                correct_negatives,
                pod,
                far,
                csi,
                bias
            ])

            inserted += 1

    # --------------------------------------------------
    # 5. DISPLAY SEASONAL CONUS RESULTS
    # --------------------------------------------------

    print("\nSEASONAL CONUS RESULTS: ANY HAZARD, SLGT+")
    print("=" * 70)

    print(
        f"{'PERIOD':<15}"
        f"{'H':>10}"
        f"{'FA':>10}"
        f"{'M':>10}"
        f"{'CN':>10}"
        f"{'POD':>9}"
        f"{'FAR':>9}"
        f"{'CSI':>9}"
        f"{'BIAS':>9}"
    )

    for key, counts in contingency.items():

        if key[0] != "CONUS" or key[2] != "SEASONAL":
            continue

        pod, far, csi, bias = calculate_scores(
            counts["H"],
            counts["FA"],
            counts["M"]
        )

        print(
            f"{key[3]:<15}"
            f"{counts['H']:>10,}"
            f"{counts['FA']:>10,}"
            f"{counts['M']:>10,}"
            f"{counts['CN']:>10,}"
            f"{format_score(pod):>9}"
            f"{format_score(far):>9}"
            f"{format_score(csi):>9}"
            f"{format_score(bias):>9}"
        )

    # --------------------------------------------------
    # 6. DISPLAY OUTPUT SUMMARY
    # --------------------------------------------------

    print("\nOUTPUT SUMMARY")
    print("=" * 70)

    print(f"Total records written: {inserted:,}")

    for geo_level in ["CONUS", "STATE"]:

        count = sum(
            1 for key in contingency
            if key[0] == geo_level
        )

        print(f"  {geo_level}: {count:,} records")

    print("\nTime periods:")

    for period_type in ["SEASONAL", "ANNUAL"]:

        count = sum(
            1 for key in contingency
            if key[2] == period_type
        )

        print(f"  {period_type}: {count:,} records")

    print("\nVERIFICATION STATISTICS COMPLETE")
    print(f"Results saved to: {VERIFICATION_STATS}")

# ---------------------------------------------------------------------
# VALIDATE ANY_OBS CONSISTENCY
# ---------------------------------------------------------------------

def validate_any_observations():

    mismatches = 0
    cells_checked = 0

    with arcpy.da.SearchCursor(
        DAILY_VERIFICATION,
        ["ANY_OBS", "TORN_OBS", "WIND_OBS", "HAIL_OBS"]
    ) as cursor:

        for any_obs, tornado, wind, hail in cursor:

            cells_checked += 1

            expected = int(
                tornado == 1 or
                wind == 1 or
                hail == 1
            )

            if any_obs != expected:
                mismatches += 1

    print("\nANY_OBS CONSISTENCY CHECK")
    print("--------------------------------")
    print(f"Cells checked: {cells_checked:,}")
    print(f"Mismatches: {mismatches:,}")

    if mismatches > 0:
        raise RuntimeError(
            "ANY_OBS does not consistently equal the union "
            "of tornado, wind, and hail observations."
        )

    print("ANY_OBS consistency check passed.")

# ---------------------------------------------------------------------
# DAILY STORM REPORT DENSITY
# ---------------------------------------------------------------------

def calculate_daily_report_density():
    """
    Calculate daily storm-report density by categorical outlook
    risk, hazard, and geographic area.

    Args:
        None. Uses DAILY_VERIFICATION, VERIFICATION_GRID,
        REPORT_COUNTS, and global project configuration.

    Returns:
        None. Creates and populates DAILY_DENSITY with daily
        report counts, grid-cell areas, and density metrics.
    """
    density_hazards = ["TORNADO", "WIND", "HAIL", "ANY"]

    SQ_METERS_PER_SQ_KM = 1_000_000

    # --------------------------------------------------
    # READ GRID-CELL AREAS
    # --------------------------------------------------

    print("\nReading verification grid areas...")

    cell_area = {}

    with arcpy.da.SearchCursor(
        VERIFICATION_GRID,
        ["CELL_ID", "SHAPE@AREA"]
    ) as cursor:

        for cell_id, area_m2 in cursor:

            if cell_id is None or area_m2 is None or area_m2 <= 0:
                raise RuntimeError(
                    "Invalid grid-cell ID or area encountered."
                )

            if cell_id in cell_area:
                raise RuntimeError(
                    f"Duplicate grid-cell ID found: {cell_id}"
                )

            cell_area[cell_id] = (
                area_m2 / SQ_METERS_PER_SQ_KM
            )

    grid_count = len(cell_area)

    if grid_count != 1263:
        raise RuntimeError(
            f"Expected 1,263 verification grid cells, found {grid_count}."
        )

    print(f"Grid cells: {grid_count:,}")

    # --------------------------------------------------
    # READ DAILY GRID-CELL OUTLOOK ASSIGNMENTS
    # --------------------------------------------------

    print("\nReading daily verification records...")

    # Key: (outlook_date, cell_id)
    # Values: (state, region, risk, level)

    cell_day_info = {}
    date_cell_counts = {}

    with arcpy.da.SearchCursor(
        DAILY_VERIFICATION,
        [
            "CELL_ID",
            "OUTLOOK_DATE",
            "STATE",
            "REGION",
            "CAT_RISK",
            "CAT_LEVEL"
        ]
    ) as cursor:

        for cell_id, outlook_date, state, region, risk, level in cursor:

            if outlook_date is None:
                raise RuntimeError(
                    "Null OUTLOOK_DATE found in Daily_Verification."
                )

            outlook_date = normalize_date(outlook_date)

            if cell_id not in cell_area:
                raise RuntimeError(
                    f"Unknown grid-cell ID in Daily_Verification: {cell_id}"
                )

            if None in (state, region, risk, level):
                raise RuntimeError(
                    f"Missing geographic or outlook information "
                    f"for cell {cell_id} on {outlook_date}."
                )

            key = (outlook_date, cell_id)

            if key in cell_day_info:
                raise RuntimeError(
                    f"Duplicate grid-cell/day record: {key}"
                )

            cell_day_info[key] = (
                state,
                region,
                risk,
                level
            )

            date_cell_counts[outlook_date] = (
                date_cell_counts.get(outlook_date, 0) + 1
            )

    outlook_dates = set(date_cell_counts)

    # Verify expected date coverage
    expected_dates = {
        START_DATE + datetime.timedelta(days=i)
        for i in range((END_DATE - START_DATE).days + 1)
    }

    missing_dates = expected_dates - outlook_dates
    unexpected_dates = outlook_dates - expected_dates

    if missing_dates or unexpected_dates:
        raise RuntimeError(
            f"Daily verification date coverage is incomplete. "
            f"Missing: {len(missing_dates)}, "
            f"Unexpected: {len(unexpected_dates)}."
        )

    # Verify each date contains every grid cell
    for outlook_date, record_count in date_cell_counts.items():

        if record_count != grid_count:
            raise RuntimeError(
                f"{outlook_date}: expected {grid_count} grid-cell "
                f"records, found {record_count}."
            )

    print(f"Outlook dates found: {len(outlook_dates):,}")
    print(f"Grid-cell-days found: {len(cell_day_info):,}")

    
    # --------------------------------------------------
    # REUSE REPORT-TO-GRID ASSIGNMENTS
    # --------------------------------------------------

    print("\nUsing existing report-to-grid assignments...")

    report_counts = REPORT_COUNTS

    print(f"Report-count entries available: {len(report_counts):,}")


    # --------------------------------------------------
    # AGGREGATE DAILY REPORT COUNTS BY RISK LEVEL
    # --------------------------------------------------

    print("\nCalculating daily density metrics...")

    # Key:
    # (date, geo_level, geo_name, risk, level, hazard)
    #
    # Values:
    # [report_count, grid_cells, area_km2, cells_with_reports]

    daily_results = {}

    for (outlook_date, cell_id), (
        state,
        region,
        risk,
        level
    ) in cell_day_info.items():

        area_km2 = cell_area[cell_id]

        # Geographic scopes for this grid cell
        geographic_scopes = [
            ("CONUS", "CONUS"),
            ("REGION", region),
            ("STATE", state)
        ]

        for geo_level, geo_name in geographic_scopes:

            for hazard in density_hazards:

                if hazard == "ANY":

                    # ANY is the sum of all individual hazard reports.
                    # Reports are not deduplicated across hazards.

                    report_count = sum(
                        report_counts.get(
                            (outlook_date, individual_hazard, cell_id),
                            0
                        )
                        for individual_hazard in [
                            "TORNADO",
                            "WIND",
                            "HAIL"
                        ]
                    )

                else:

                    report_count = report_counts.get(
                        (outlook_date, hazard, cell_id),
                        0
                    )

                key = (
                    outlook_date,
                    geo_level,
                    geo_name,
                    risk,
                    level,
                    hazard
                )

                if key not in daily_results:

                    daily_results[key] = [
                        0,      # Reports
                        0,      # Grid cells
                        0.0,    # Area
                        0       # Cells with reports
                    ]

                daily_results[key][0] += report_count
                daily_results[key][1] += 1
                daily_results[key][2] += area_km2

                if report_count > 0:
                    daily_results[key][3] += 1

    # --------------------------------------------------
    # CREATE DAILY DENSITY TABLE
    # --------------------------------------------------

    print("\nCreating daily density table...")

    if arcpy.Exists(DAILY_DENSITY):
        arcpy.management.Delete(DAILY_DENSITY)

    result = arcpy.management.CreateTable(
        GDB_PATH,
        "Daily_Report_Density"
    )

    daily_fields = [
        ("OUTLOOK_DATE", "DATE"),
        ("YEAR", "SHORT"),
        ("SEASON", "TEXT", 3),
        ("SEASON_YR", "SHORT"),
        ("GEO_LEVEL", "TEXT", 8),
        ("GEO_NAME", "TEXT", 20),
        ("CAT_RISK", "TEXT", 5),
        ("CAT_LEVEL", "SHORT"),
        ("HAZARD", "TEXT", 8),
        ("REPORT_COUNT", "LONG"),
        ("GRID_CELLS", "LONG"),
        ("AREA_KM2", "DOUBLE"),
        ("REPORTS_PER_1000KM2", "DOUBLE"),
        ("REPORTS_PER_GRID_CELL", "DOUBLE"),
        ("CELLS_WITH_REPORTS", "LONG"),
        ("CELL_REPORT_PERCENT", "DOUBLE")
    ]

    for field in daily_fields:

        name = field[0]
        field_type = field[1]

        if field_type == "TEXT":

            arcpy.management.AddField(
                DAILY_DENSITY,
                name,
                field_type,
                field_length=field[2]
            )

        else:

            arcpy.management.AddField(
                DAILY_DENSITY,
                name,
                field_type
            )

    # --------------------------------------------------
    # POPULATE DAILY DENSITY TABLE
    # --------------------------------------------------

    insert_fields = [field[0] for field in daily_fields]

    inserted = 0

    with arcpy.da.InsertCursor(
        DAILY_DENSITY,
        insert_fields
    ) as cursor:

        for key, values in daily_results.items():

            (
                outlook_date,
                geo_level,
                geo_name,
                risk,
                level,
                hazard
            ) = key

            (
                report_count,
                grid_cells,
                area_km2,
                cells_with_reports
            ) = values

            season, season_year = get_season(outlook_date)

            reports_per_1000km2 = (
                report_count / (area_km2 / 1000)
                if area_km2 > 0 else None
            )

            reports_per_grid_cell = (
                report_count / grid_cells
                if grid_cells > 0 else None
            )

            cell_report_percent = (
                cells_with_reports / grid_cells * 100
                if grid_cells > 0 else None
            )

            cursor.insertRow([
                datetime.datetime.combine(
                    outlook_date,
                    datetime.time.min
                ),
                outlook_date.year,
                season,
                season_year,
                geo_level,
                geo_name,
                risk,
                level,
                hazard,
                report_count,
                grid_cells,
                area_km2,
                reports_per_1000km2,
                reports_per_grid_cell,
                cells_with_reports,
                cell_report_percent
            ])

            inserted += 1

    # --------------------------------------------------
    # SUMMARY
    # --------------------------------------------------

    print("\nDAILY REPORT DENSITY COMPLETE")
    print("--------------------------------")
    print(f"Outlook dates: {len(outlook_dates):,}")
    print(f"Grid-cell-days: {len(cell_day_info):,}")
    print(f"Daily summary records: {inserted:,}")
    print(f"Output: {DAILY_DENSITY}")

# ---------------------------------------------------------------------
# CREATE MONTHLY, SEASONAL, AND ANNUAL REPORT DENSITY SUMMARIES
# ---------------------------------------------------------------------
def create_report_density_summaries():
    """
    Aggregate daily storm-report density into monthly, seasonal,
    and annual summaries by geographic area, outlook risk, and hazard.

    Args:
        None. Reads daily density records from DAILY_DENSITY.

    Returns:
        None. Creates and populates SUMMARY_TABLE with aggregated
        report counts and average daily density metrics.
    """

    # --------------------------------------------------
    # AGGREGATE DAILY DENSITY RECORDS
    # --------------------------------------------------

    # Key:
    # (period_type, period, geo_level, geo_name, risk, level, hazard)
    #
    # Values:
    # dates
    # total_reports
    # total_cell_days
    # daily_reports
    # daily_density
    # daily_per_cell
    # daily_percent

    summary_results = {}

    with arcpy.da.SearchCursor(
        DAILY_DENSITY,
        [
            "OUTLOOK_DATE",
            "YEAR",
            "SEASON",
            "SEASON_YR",
            "GEO_LEVEL",
            "GEO_NAME",
            "CAT_RISK",
            "CAT_LEVEL",
            "HAZARD",
            "REPORT_COUNT",
            "GRID_CELLS",
            "REPORTS_PER_1000KM2",
            "REPORTS_PER_GRID_CELL",
            "CELL_REPORT_PERCENT"
        ]
    ) as cursor:

        for row in cursor:

            (
                outlook_date,
                year,
                season,
                season_year,
                geo_level,
                geo_name,
                risk,
                level,
                hazard,
                report_count,
                grid_cells,
                reports_per_1000km2,
                reports_per_grid_cell,
                cell_report_percent
            ) = row

            if outlook_date is None:
                raise RuntimeError(
                    "Null OUTLOOK_DATE found in Daily_Report_Density."
                )

            outlook_date = normalize_date(outlook_date)

            if None in (
                year,
                season,
                season_year,
                geo_level,
                geo_name,
                risk,
                level,
                hazard,
                report_count,
                grid_cells,
                reports_per_1000km2,
                reports_per_grid_cell,
                cell_report_percent
            ):
                raise RuntimeError(
                    f"Missing density value for {outlook_date}, "
                    f"{geo_level}, {geo_name}, {risk}, {hazard}."
                )

            if grid_cells <= 0 or report_count < 0:
                raise RuntimeError(
                    f"Invalid density counts for {outlook_date}, "
                    f"{geo_level}, {geo_name}, {risk}, {hazard}."
                )

            if (
                reports_per_1000km2 < 0 or
                reports_per_grid_cell < 0 or
                not 0 <= cell_report_percent <= 100
            ):
                raise RuntimeError(
                    f"Invalid density metric for {outlook_date}, "
                    f"{geo_level}, {geo_name}, {risk}, {hazard}."
                )

            # Period definitions
            periods = [
                (
                    "MONTHLY",
                    outlook_date.strftime("%Y-%m")
                ),
                (
                    "SEASONAL",
                    f"{season} {season_year}"
                ),
                (
                    "ANNUAL",
                    str(year)
                )
            ]

            for period_type, period in periods:

                key = (
                    period_type,
                    period,
                    geo_level,
                    geo_name,
                    risk,
                    level,
                    hazard
                )

                if key not in summary_results:

                    summary_results[key] = {
                        "dates": set(),
                        "total_reports": 0,
                        "total_cell_days": 0,
                        "daily_reports": [],
                        "daily_density": [],
                        "daily_per_cell": [],
                        "daily_percent": []
                    }

                result = summary_results[key]

                # Prevent duplicate daily contributions
                if outlook_date in result["dates"]:
                    raise RuntimeError(
                        f"Duplicate daily density record for "
                        f"{outlook_date}, {key}."
                    )

                result["dates"].add(outlook_date)

                result["total_reports"] += report_count
                result["total_cell_days"] += grid_cells

                result["daily_reports"].append(report_count)
                result["daily_density"].append(reports_per_1000km2)
                result["daily_per_cell"].append(reports_per_grid_cell)
                result["daily_percent"].append(cell_report_percent)

    if not summary_results:
        raise RuntimeError(
            "No daily density records were found. "
            "Cannot create report density summaries."
        )

    # --------------------------------------------------
    # CREATE SUMMARY TABLE
    # --------------------------------------------------

    print("\nCreating report density summary table...")

    if arcpy.Exists(SUMMARY_TABLE):
        arcpy.management.Delete(SUMMARY_TABLE)

    arcpy.management.CreateTable(
        GDB_PATH,
        "Report_Density_Summary"
    )

    summary_fields = [
        ("PERIOD_TYPE", "TEXT", 8),
        ("PERIOD", "TEXT", 12),
        ("GEO_LEVEL", "TEXT", 8),
        ("GEO_NAME", "TEXT", 20),
        ("CAT_RISK", "TEXT", 5),
        ("CAT_LEVEL", "SHORT"),
        ("HAZARD", "TEXT", 8),
        ("DAYS_INCLUDED", "LONG"),
        ("TOTAL_REPORTS", "LONG"),
        ("TOTAL_CELL_DAYS", "LONG"),
        ("AVG_DAILY_REPORTS", "DOUBLE"),
        ("AVG_REPORTS_PER_1000KM2", "DOUBLE"),
        ("AVG_REPORTS_PER_GRID_CELL", "DOUBLE"),
        ("AVG_CELL_REPORT_PERCENT", "DOUBLE")
    ]

    for field in summary_fields:

        name = field[0]
        field_type = field[1]

        if field_type == "TEXT":

            arcpy.management.AddField(
                SUMMARY_TABLE,
                name,
                field_type,
                field_length=field[2]
            )

        else:

            arcpy.management.AddField(
                SUMMARY_TABLE,
                name,
                field_type
            )

    # --------------------------------------------------
    # POPULATE SUMMARY TABLE
    # --------------------------------------------------

    summary_insert_fields = [
        field[0] for field in summary_fields
    ]

    summary_inserted = 0

    with arcpy.da.InsertCursor(
        SUMMARY_TABLE,
        summary_insert_fields
    ) as cursor:

        for key, values in summary_results.items():

            (
                period_type,
                period,
                geo_level,
                geo_name,
                risk,
                level,
                hazard
            ) = key

            days = len(values["dates"])

            if days == 0:
                raise RuntimeError(
                    f"No contributing days found for {key}."
                )

            # Calculate average daily metrics.

            avg_daily_reports = (
                sum(values["daily_reports"]) / days
            )

            avg_reports_per_1000km2 = (
                sum(values["daily_density"]) / days
            )

            avg_reports_per_grid_cell = (
                sum(values["daily_per_cell"]) / days
            )

            avg_cell_report_percent = (
                sum(values["daily_percent"]) / days
            )

            cursor.insertRow([
                period_type,
                period,
                geo_level,
                geo_name,
                risk,
                level,
                hazard,
                days,
                values["total_reports"],
                values["total_cell_days"],
                avg_daily_reports,
                avg_reports_per_1000km2,
                avg_reports_per_grid_cell,
                avg_cell_report_percent
            ])

            summary_inserted += 1

    # --------------------------------------------------
    # SUMMARY
    # --------------------------------------------------

    print("\nREPORT DENSITY SUMMARIES COMPLETE")
    print("-----------------------------------")
    print(f"Daily records: {arcpy.management.GetCount(DAILY_DENSITY)[0]}")
    print(f"Summary records: {summary_inserted:,}")
    print(f"Summary output: {SUMMARY_TABLE}")

# ---------------------------------------------------------------------
# REPORT DENSITY QUALITY CONTROL
# ---------------------------------------------------------------------

def validate_report_density():
    """
    Validate daily and aggregated storm-report density records.

    Args:
        None. Reads DAILY_DENSITY, DAILY_VERIFICATION, and SUMMARY_TABLE.

    Returns:
        None. Raises RuntimeError if any quality-control checks fail.
    """

    print("\nREPORT DENSITY QUALITY CONTROL")
    print("=" * 55)

    # --------------------------------------------------
    # 1. CHECK DAILY GEOGRAPHIC AGGREGATION
    # --------------------------------------------------

    print("\n1. Checking geographic aggregation...")

    metric_fields = [
        "REPORT_COUNT",
        "GRID_CELLS",
        "AREA_KM2",
        "CELLS_WITH_REPORTS"
    ]

    daily_totals = {}

    with arcpy.da.SearchCursor(
        DAILY_DENSITY,
        [
            "OUTLOOK_DATE",
            "GEO_LEVEL",
            "GEO_NAME",
            "CAT_RISK",
            "HAZARD"
        ] + metric_fields
    ) as cursor:

        for row in cursor:

            (
                date_value,
                geo_level,
                geo_name,
                risk,
                hazard,
                *metrics
            ) = row

            if date_value is None:
                raise RuntimeError(
                    "Null OUTLOOK_DATE found in Daily_Report_Density."
                )

            date_value = normalize_date(date_value)

            key = (date_value, risk, hazard)

            if key not in daily_totals:
                daily_totals[key] = {}

            geographic_key = (geo_level, geo_name)

            if geographic_key in daily_totals[key]:
                raise RuntimeError(
                    f"Duplicate geographic density record: "
                    f"{key}, {geographic_key}"
                )

            daily_totals[key][geographic_key] = metrics

    aggregation_mismatches = []

    for key, geographic_values in daily_totals.items():

        conus = geographic_values.get(("CONUS", "CONUS"))

        if conus is None:
            aggregation_mismatches.append(
                (key, "Missing CONUS record")
            )
            continue

        for geo_level in ["REGION", "STATE"]:

            # Include only geographic records that actually exist.
            # A region or state with no cells in a risk category
            # does not need to have a record for that category.

            geographic_records = [
                values
                for (level, name), values in geographic_values.items()
                if level == geo_level
            ]

            geographic_sums = [
                sum(values[i] for values in geographic_records)
                for i in range(len(metric_fields))
            ]

            for i, field in enumerate(metric_fields):

                if abs(conus[i] - geographic_sums[i]) > 0.01:

                    aggregation_mismatches.append(
                        (
                            key,
                            geo_level,
                            field,
                            conus[i],
                            geographic_sums[i]
                        )
                    )

    print(
        f"  Date/risk/hazard groups checked: "
        f"{len(daily_totals):,}"
    )

    print(
        f"  Geographic aggregation mismatches: "
        f"{len(aggregation_mismatches):,}"
    )

    if aggregation_mismatches:

        print("\n  First 10 geographic mismatches:")

        for mismatch in aggregation_mismatches[:10]:
            print(f"    {mismatch}")

    else:
        print("  Geographic aggregation passed.")

    # --------------------------------------------------
    # 2. CHECK MISSING GEOGRAPHIC ASSIGNMENTS
    # --------------------------------------------------

    print("\n2. Checking geographic assignments...")

    missing_state = 0
    missing_region = 0

    with arcpy.da.SearchCursor(
        DAILY_VERIFICATION,
        ["STATE", "REGION"]
    ) as cursor:

        for state, region in cursor:

            if not state:
                missing_state += 1

            if not region:
                missing_region += 1

    print(f"  Records missing STATE:  {missing_state:,}")
    print(f"  Records missing REGION: {missing_region:,}")

    # --------------------------------------------------
    # 3. CHECK SUMMARY PERIOD COUNTS
    # --------------------------------------------------

    print("\n3. Checking summary period records...")

    period_counts = {}
    geographic_counts = {}

    with arcpy.da.SearchCursor(
        SUMMARY_TABLE,
        ["PERIOD_TYPE", "GEO_LEVEL"]
    ) as cursor:

        for period_type, geo_level in cursor:

            if period_type is None or geo_level is None:
                raise RuntimeError(
                    "Null period or geographic level in summary table."
                )

            period_counts[period_type] = (
                period_counts.get(period_type, 0) + 1
            )

            key = (period_type, geo_level)

            geographic_counts[key] = (
                geographic_counts.get(key, 0) + 1
            )

    for period_type, count in sorted(period_counts.items()):
        print(f"  {period_type}: {count:,}")

    print("\n  Summary records by geographic level:")

    for (period_type, geo_level), count in sorted(
        geographic_counts.items()
    ):
        print(
            f"    {period_type} | {geo_level}: {count:,}"
        )

    # Verify all expected period types exist
    expected_period_types = {
        "MONTHLY",
        "SEASONAL",
        "ANNUAL"
    }

    missing_period_types = (
        expected_period_types - set(period_counts)
    )

    # --------------------------------------------------
    # 4. CHECK DAILY DENSITY VALUES
    # --------------------------------------------------

    print("\n4. Checking daily density values...")

    zero_area = 0
    invalid_report_counts = 0
    invalid_percentages = 0
    invalid_density_metrics = 0

    with arcpy.da.SearchCursor(
        DAILY_DENSITY,
        [
            "AREA_KM2",
            "REPORT_COUNT",
            "GRID_CELLS",
            "REPORTS_PER_1000KM2",
            "REPORTS_PER_GRID_CELL",
            "CELLS_WITH_REPORTS",
            "CELL_REPORT_PERCENT"
        ]
    ) as cursor:

        for (
            area,
            report_count,
            grid_cells,
            reports_per_1000km2,
            reports_per_cell,
            cells_with_reports,
            cell_percent
        ) in cursor:

            if area is None or area <= 0:
                zero_area += 1

            if (
                report_count is None or
                report_count < 0 or
                grid_cells is None or
                grid_cells <= 0 or
                cells_with_reports is None or
                cells_with_reports < 0 or
                cells_with_reports > grid_cells
            ):
                invalid_report_counts += 1

            if (
                cell_percent is None or
                not 0 <= cell_percent <= 100
            ):
                invalid_percentages += 1

            if (
                reports_per_1000km2 is None or
                reports_per_1000km2 < 0 or
                reports_per_cell is None or
                reports_per_cell < 0
            ):
                invalid_density_metrics += 1

    print(f"  Invalid areas: {zero_area:,}")
    print(f"  Invalid report/grid-cell counts: {invalid_report_counts:,}")
    print(f"  Invalid cell percentages: {invalid_percentages:,}")
    print(f"  Invalid density metrics: {invalid_density_metrics:,}")

    # --------------------------------------------------
    # 5. CHECK SUMMARY DAY COUNTS AND METRICS
    # --------------------------------------------------

    print("\n5. Checking summary values...")

    invalid_days = 0
    invalid_summary_metrics = 0

    with arcpy.da.SearchCursor(
        SUMMARY_TABLE,
        [
            "DAYS_INCLUDED",
            "TOTAL_REPORTS",
            "TOTAL_CELL_DAYS",
            "AVG_DAILY_REPORTS",
            "AVG_REPORTS_PER_1000KM2",
            "AVG_REPORTS_PER_GRID_CELL",
            "AVG_CELL_REPORT_PERCENT"
        ]
    ) as cursor:

        for (
            days,
            total_reports,
            total_cell_days,
            avg_daily_reports,
            avg_reports_per_1000km2,
            avg_reports_per_cell,
            avg_cell_percent
        ) in cursor:

            if days is None or days <= 0:
                invalid_days += 1

            if (
                total_reports is None or
                total_reports < 0 or
                total_cell_days is None or
                total_cell_days <= 0
            ):
                invalid_summary_metrics += 1

            if (
                avg_daily_reports is None or
                avg_daily_reports < 0 or
                avg_reports_per_1000km2 is None or
                avg_reports_per_1000km2 < 0 or
                avg_reports_per_cell is None or
                avg_reports_per_cell < 0 or
                avg_cell_percent is None or
                not 0 <= avg_cell_percent <= 100
            ):
                invalid_summary_metrics += 1

    print(f"  Invalid summary day counts: {invalid_days:,}")
    print(f"  Invalid summary metrics: {invalid_summary_metrics:,}")

    # --------------------------------------------------
    # 6. FINAL QUALITY CONTROL SUMMARY
    # --------------------------------------------------

    daily_count = int(
        arcpy.management.GetCount(DAILY_DENSITY)[0]
    )

    summary_count = int(
        arcpy.management.GetCount(SUMMARY_TABLE)[0]
    )

    print("\nFINAL QUALITY CONTROL SUMMARY")
    print("=" * 55)

    print(f"Daily density records: {daily_count:,}")
    print(f"Summary records: {summary_count:,}")
    print(f"Geographic mismatches: {len(aggregation_mismatches):,}")
    print(f"Missing STATE assignments: {missing_state:,}")
    print(f"Missing REGION assignments: {missing_region:,}")
    print(f"Missing summary period types: {len(missing_period_types):,}")
    print(f"Invalid daily areas: {zero_area:,}")
    print(f"Invalid daily counts: {invalid_report_counts:,}")
    print(f"Invalid daily percentages: {invalid_percentages:,}")
    print(f"Invalid daily density metrics: {invalid_density_metrics:,}")
    print(f"Invalid summary day counts: {invalid_days:,}")
    print(f"Invalid summary metrics: {invalid_summary_metrics:,}")

    # --------------------------------------------------
    # FINAL PASS / FAIL
    # --------------------------------------------------

    qc_failed = (
        len(aggregation_mismatches) > 0 or
        missing_state > 0 or
        missing_region > 0 or
        len(missing_period_types) > 0 or
        zero_area > 0 or
        invalid_report_counts > 0 or
        invalid_percentages > 0 or
        invalid_density_metrics > 0 or
        invalid_days > 0 or
        invalid_summary_metrics > 0 or
        daily_count == 0 or
        summary_count == 0
    )

    if qc_failed:

        raise RuntimeError(
            "REPORT DENSITY QUALITY CONTROL FAILED. "
            "Review the diagnostic output above."
        )

    print("\nSUCCESS: All report density QC checks passed.")

# --------------------------------------------------
# HELPER FUNCTIONS TO EXPORT DATA AS .csv
# --------------------------------------------------

def export_table_to_csv(table_path, csv_path):
    """Export a geodatabase table to CSV using its full field names."""

    fields = [
        field.name
        for field in arcpy.ListFields(table_path)
        if field.type not in ["OID", "Geometry", "Blob", "Raster"]
    ]

    os.makedirs(os.path.dirname(csv_path), exist_ok=True)

    with open(csv_path, "w", newline="", encoding="utf-8") as csv_file:

        writer = csv.writer(csv_file)

        # Write full field names as the CSV header.
        writer.writerow(fields)

        # Export all table records.
        with arcpy.da.SearchCursor(table_path, fields) as cursor:

            for row in cursor:

                values = [
                    value.isoformat() if isinstance(
                        value, (datetime.date, datetime.datetime)
                    ) else value
                    for value in row
                ]

                writer.writerow(values)

    print(f"Exported: {csv_path}")

def export_seasonal_verification_summary():
    """Combine seasonal CONUS statistics into four poster-ready records."""

    seasonal_results = {}

    fields = [
        "GEO_LEVEL",
        "PERIOD_TYPE",
        "PERIOD",
        "DAYS_INCLUDED",
        "CELL_DAYS",
        "HITS",
        "FALSE_ALARMS",
        "MISSES",
        "CORRECT_NEG"
    ]

    with arcpy.da.SearchCursor(VERIFICATION_STATS, fields) as cursor:

        for row in cursor:

            (
                geo_level,
                period_type,
                period,
                days,
                cell_days,
                hits,
                false_alarms,
                misses,
                correct_negatives
            ) = row

            if geo_level != "CONUS" or period_type != "SEASONAL":
                continue

            season = period.split()[0]

            if season not in seasonal_results:

                seasonal_results[season] = {
                    "DAYS_INCLUDED": 0,
                    "CELL_DAYS": 0,
                    "HITS": 0,
                    "FALSE_ALARMS": 0,
                    "MISSES": 0,
                    "CORRECT_NEG": 0
                }

            totals = seasonal_results[season]

            totals["DAYS_INCLUDED"] += days
            totals["CELL_DAYS"] += cell_days
            totals["HITS"] += hits
            totals["FALSE_ALARMS"] += false_alarms
            totals["MISSES"] += misses
            totals["CORRECT_NEG"] += correct_negatives

    if not seasonal_results:
        raise RuntimeError(
            "No CONUS seasonal verification records found."
        )

    csv_path = os.path.join(
        OUTPUT_DIR,
        "Seasonal_Verification_Summary.csv"
    )

    output_fields = [
        "SEASON",
        "DAYS_INCLUDED",
        "CELL_DAYS",
        "HITS",
        "FALSE_ALARMS",
        "MISSES",
        "CORRECT_NEG",
        "POD",
        "FAR",
        "CSI",
        "BIAS"
    ]

    season_order = ["DJF", "MAM", "JJA", "SON"]

    with open(csv_path, "w", newline="", encoding="utf-8") as csv_file:

        writer = csv.writer(csv_file)
        writer.writerow(output_fields)

        for season in season_order:
            if season not in seasonal_results:
                continue

            totals = seasonal_results[season]

            totals = seasonal_results[season]

            pod, far, csi, bias = calculate_scores(
                totals["HITS"],
                totals["FALSE_ALARMS"],
                totals["MISSES"]
            )

            writer.writerow([
                season,
                totals["DAYS_INCLUDED"],
                totals["CELL_DAYS"],
                totals["HITS"],
                totals["FALSE_ALARMS"],
                totals["MISSES"],
                totals["CORRECT_NEG"],
                pod,
                far,
                csi,
                bias
            ])

    print(f"Exported: {csv_path}")

# --------------------------------------------------
# FINAL .csv EXPORT FUNCTION
# --------------------------------------------------

def export_project_csvs():
    """Export the final verification and report-density CSV files."""

    print("\nEXPORTING PROJECT CSV FILES")
    print("=" * 55)

    # Export complete verification statistics.
    export_table_to_csv(
        VERIFICATION_STATS,
        os.path.join(OUTPUT_DIR, "Verification_Statistics.csv")
    )

    # Export the four combined seasonal verification records.
    export_seasonal_verification_summary()

    # Export existing report-density averages without recalculation.
    export_table_to_csv(
        SUMMARY_TABLE,
        os.path.join(OUTPUT_DIR, "Report_Density_Summary.csv")
    )

    print("\nCSV EXPORTS COMPLETE")
    print(f"Output directory: {OUTPUT_DIR}")

# --------------------------------------------------
# CREATE ANNUAL STATE CSI MAP
# --------------------------------------------------

def export_annual_state_csi_map():
    """
    Export an annual state-level CSI choropleth for
    ANY hazard at the SLGT+ categorical outlook threshold.
    """

    print("\nEXPORTING ANNUAL STATE CSI MAP")
    print("=" * 55)

    map_year = END_DATE.year

    if START_DATE.year != END_DATE.year:
        raise ValueError(
            "The annual state CSI map requires a single-year date range."
        )

    # --------------------------------------------------
    # 1. READ ANNUAL STATE CSI RECORDS
    # --------------------------------------------------

    where_clause = (
        f"GEO_LEVEL = 'STATE' "
        f"AND PERIOD_TYPE = 'ANNUAL' "
        f"AND PERIOD = '{map_year}'"
    )

    state_csi = {}

    with arcpy.da.SearchCursor(
        VERIFICATION_STATS,
        ["GEO_NAME", "CSI"],
        where_clause
    ) as cursor:

        for state, csi in cursor:

            if state in state_csi:
                raise RuntimeError(
                    f"Duplicate annual CSI record for {state}."
                )

            if csi is not None and not 0 <= csi <= 1:
                raise ValueError(
                    f"Invalid CSI value for {state}: {csi}"
                )

            state_csi[state] = csi

    if not state_csi:
        raise RuntimeError(
            f"No annual state CSI records found for {map_year}."
        )

    print(f"  State CSI records found: {len(state_csi)}")

    # --------------------------------------------------
    # 2. PREPARE MAP PROJECTION AND COLORS
    # --------------------------------------------------

    target_sr = arcpy.SpatialReference(5070)

    cmap = get_cmap("YlOrRd")
    norm = Normalize(vmin=0, vmax=1)

    missing_color = "#D9D9D9"
    boundary_color = "#444444"

    # --------------------------------------------------
    # 3. DRAW STATE POLYGONS
    # --------------------------------------------------

    fig = Figure(figsize=(13, 8))
    canvas = FigureCanvasAgg(fig)
    ax = fig.subplots()

    all_x = []
    all_y = []

    boundary_states = set()

    with arcpy.da.SearchCursor(
        CONUS_STATES,
        ["STUSPS", "SHAPE@"]
    ) as cursor:

        for state, geometry in cursor:

            boundary_states.add(state)

            csi = state_csi.get(state)

            if csi is None:
                face_color = missing_color
            else:
                face_color = cmap(norm(csi))

            # Project state geometry to Albers Equal Area.
            projected_geometry = geometry.projectAs(target_sr)

            # Draw each polygon part.
            for part_index in range(
                projected_geometry.partCount
            ):

                part = projected_geometry.getPart(part_index)

                ring = []

                for point in part:

                    if point is None:

                        if len(ring) >= 3:

                            polygon = Polygon(
                                ring,
                                closed=True,
                                facecolor=face_color,
                                edgecolor=boundary_color,
                                linewidth=0.5
                            )

                            ax.add_patch(polygon)

                        ring = []

                    else:

                        x, y = point.X, point.Y
                        ring.append((x, y))

                        all_x.append(x)
                        all_y.append(y)

                # Add the final ring in the part.
                if len(ring) >= 3:

                    polygon = Polygon(
                        ring,
                        closed=True,
                        facecolor=face_color,
                        edgecolor=boundary_color,
                        linewidth=0.5
                    )

                    ax.add_patch(polygon)

    # --------------------------------------------------
    # 4. VALIDATE STATE MATCHING
    # --------------------------------------------------

    unmatched_states = (
        set(state_csi) - boundary_states
    )

    if unmatched_states:
        raise RuntimeError(
            "CSI records could not be matched to state boundaries: "
            f"{sorted(unmatched_states)}"
        )

    matched_states = (
        set(state_csi) & boundary_states
    )

    print(f"  States matched to boundaries: {len(matched_states)}")
    print(
        "  States without CSI values:",
        sum(value is None for value in state_csi.values())
    )

    # --------------------------------------------------
    # 5. FORMAT GEOGRAPHIC LAYOUT
    # --------------------------------------------------

    margin_x = (max(all_x) - min(all_x)) * 0.025
    margin_y = (max(all_y) - min(all_y)) * 0.025

    ax.set_xlim(
        min(all_x) - margin_x,
        max(all_x) + margin_x
    )

    ax.set_ylim(
        min(all_y) - margin_y,
        max(all_y) + margin_y
    )

    ax.set_aspect("equal")
    ax.axis("off")

    ax.set_title(
        f"{map_year} Annual State CSI — Any Hazard (SLGT+)",
        fontsize=17,
        fontweight="bold",
        pad=18
    )

    # --------------------------------------------------
    # 6. ADD SCALE BAR AND NORTH ARROW
    # --------------------------------------------------

    # Scale bar: 500 km (map coordinates are meters).
    scale_bar = AnchoredSizeBar(
        ax.transData,
        500000,
        "500 km",
        loc="lower right",
        pad=0.5,
        color="black",
        frameon=True,
        size_vertical=12000,
        fontproperties=FontProperties(size=9)
    )

    ax.add_artist(scale_bar)

    # North arrow.
    ax.annotate(
        "N",
        xy=(0.94, 0.91),
        xytext=(0.94, 0.81),
        xycoords="axes fraction",
        textcoords="axes fraction",
        ha="center",
        va="center",
        fontsize=12,
        fontweight="bold",
        arrowprops=dict(
            facecolor="black",
            edgecolor="black",
            width=3,
            headwidth=10,
            headlength=12
        )
    )

    # --------------------------------------------------
    # 7. ADD LEGEND AND COLORBAR
    # --------------------------------------------------

    scalar_map = ScalarMappable(
        norm=norm,
        cmap=cmap
    )

    scalar_map.set_array([])

    colorbar = fig.colorbar(
        scalar_map,
        ax=ax,
        orientation="horizontal",
        fraction=0.045,
        pad=0.035,
        shrink=0.65
    )

    colorbar.set_label(
        "Critical Success Index (CSI)",
        fontsize=11
    )

    colorbar.set_ticks([
        0.0, 0.2, 0.4, 0.6, 0.8, 1.0
    ])

    missing_patch = Patch(
        facecolor=missing_color,
        edgecolor=boundary_color,
        label="No verification data"
    )

    ax.legend(
        handles=[missing_patch],
        loc="lower left",
        frameon=True,
        fontsize=9
    )

    # --------------------------------------------------
    # 8. SAVE MAP
    # --------------------------------------------------

    output_path = os.path.join(
        OUTPUT_DIR,
        f"Annual_State_CSI_ANY_SLGTplus_{map_year}.png"
    )

    fig.savefig(
        output_path,
        dpi=300,
        bbox_inches="tight",
        facecolor="white"
    )

    print("\nANNUAL STATE CSI MAP EXPORTED")
    print("--------------------------------")
    print(output_path)

# ---------------------------------------------------------------------
# MAIN PROGRAM
# ---------------------------------------------------------------------


def configure_toolbox_run(project_dir, start_date, end_date, rebuild_database=False):
    """Set project paths and run settings supplied by the Python toolbox."""
    global PROJECT_DIR, START_DATE, END_DATE, REBUILD_DATABASE
    global GDB_PATH, IMPORT_LOG_PATH, RAW_DIR, OUTLOOK_DIR
    global OUTLOOK_ARCHIVE_DIR, OUTLOOK_EXTRACT_DIR, REPORT_DIR
    global BOUNDARY_DIR, LOG_DIR, LOG_PATH, OUTPUT_DIR
    global GRID_STATE_JOIN, DAILY_VERIFICATION, VERIFICATION_STATS
    global DAILY_DENSITY, SUMMARY_TABLE, STATES_ALL, CONUS_STATES
    global TARGET_FEATURE_CLASSES, OUTLOOK_FC, PROJECTED_STATES, CONUS_BOUNDARY
    global FULL_FISHNET, VERIFICATION_GRID
    global GRID_CENTROIDS, OUTLOOK_5070, CENTROID_OUTLOOK_JOIN

    PROJECT_DIR = os.path.abspath(project_dir)
    START_DATE = start_date
    END_DATE = end_date
    REBUILD_DATABASE = bool(rebuild_database)

    GDB_PATH = os.path.join(PROJECT_DIR, GDB_NAME)
    IMPORT_LOG_PATH = os.path.join(GDB_PATH, IMPORT_LOG_NAME)
    RAW_DIR = os.path.join(PROJECT_DIR, "Raw_Data")
    OUTLOOK_DIR = os.path.join(RAW_DIR, "Outlooks")
    OUTLOOK_ARCHIVE_DIR = os.path.join(OUTLOOK_DIR, "Archives")
    OUTLOOK_EXTRACT_DIR = os.path.join(OUTLOOK_DIR, "Extracted")
    REPORT_DIR = os.path.join(RAW_DIR, "Reports")
    BOUNDARY_DIR = os.path.join(RAW_DIR, "Boundaries")
    LOG_DIR = os.path.join(PROJECT_DIR, "Logs")
    LOG_PATH = os.path.join(LOG_DIR, "database_build.log")
    OUTPUT_DIR = os.path.join(PROJECT_DIR, "Outputs")

    # Master feature classes
    TARGET_FEATURE_CLASSES = {
        "OUTLOOK": os.path.join(GDB_PATH, "SPC_Outlooks"),
        "TORNADO": os.path.join(GDB_PATH, "Tornado_Reports"),
        "WIND": os.path.join(GDB_PATH, "Wind_Reports"),
        "HAIL": os.path.join(GDB_PATH, "Hail_Reports")
    }

    OUTLOOK_FC = TARGET_FEATURE_CLASSES["OUTLOOK"]

    # Verification tables
    GRID_STATE_JOIN = os.path.join(GDB_PATH, "Grid_State_Join")
    DAILY_VERIFICATION = os.path.join(GDB_PATH, "Daily_Verification")
    VERIFICATION_STATS = os.path.join(GDB_PATH, "Verification_Statistics")
    DAILY_DENSITY = os.path.join(GDB_PATH, "Daily_Report_Density")
    SUMMARY_TABLE = os.path.join(GDB_PATH, "Report_Density_Summary")

    # State boundaries
    STATES_ALL = os.path.join(GDB_PATH, "US_States_TIGER2025")
    CONUS_STATES = os.path.join(GDB_PATH, "CONUS_States")
    PROJECTED_STATES = os.path.join(GDB_PATH, "CONUS_States_5070")
    CONUS_BOUNDARY = os.path.join(GDB_PATH, "CONUS_Boundary")

    # Verification grid
    FULL_FISHNET = os.path.join(GDB_PATH, "Verification_Fishnet_All")
    VERIFICATION_GRID = os.path.join(GDB_PATH, "Verification_Grid")

    # Temporary outlook verification datasets
    GRID_CENTROIDS = os.path.join(GDB_PATH, "tmp_Grid_Centroids")
    OUTLOOK_5070 = os.path.join(GDB_PATH, "tmp_Outlook_5070")
    CENTROID_OUTLOOK_JOIN = os.path.join(
        GDB_PATH, "tmp_Centroid_Outlook_Join"
    )

def main():
    """Run the complete SPC database and verification workflow."""

    # --------------------------------------------------
    # 1. PROJECT SETUP
    # --------------------------------------------------

    create_project_folders()

    logging.basicConfig(
        filename=LOG_PATH,
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        filemode="a"
    )

    if START_DATE > END_DATE:
        raise ValueError("START_DATE cannot be later than END_DATE.")

    arcpy.env.overwriteOutput = True

    create_file_geodatabase()
    create_import_log()

    completed_imports = load_completed_imports()

    print(f"Project folder: {PROJECT_DIR}")
    print(f"Output geodatabase: {GDB_PATH}")
    print(f"Processing dates: {START_DATE} through {END_DATE}")

    # --------------------------------------------------
    # 2. DOWNLOAD AND IMPORT SPC DATA
    # --------------------------------------------------

    current_date = START_DATE

    while current_date <= END_DATE:

        # Import categorical outlook
        process_outlook(
            current_date,
            completed_imports
        )

        # Import tornado, wind, and hail reports
        for report_code, hazard_name in REPORT_TYPES.items():

            process_reports(
                current_date,
                report_code,
                hazard_name,
                completed_imports
            )

        current_date += datetime.timedelta(days=1)

    # Import following day's reports to complete
    # the final 1200-1159 UTC verification period.

    next_report_date = END_DATE + datetime.timedelta(days=1)

    print(f"\nProcessing additional reports for {next_report_date}...")

    for report_code, hazard_name in REPORT_TYPES.items():

        process_reports(
            next_report_date,
            report_code,
            hazard_name,
            completed_imports
        )

    # --------------------------------------------------
    # 3. VALIDATE IMPORT COVERAGE
    # --------------------------------------------------

    validate_import_coverage()

    # --------------------------------------------------
    # 4. PREPARE BOUNDARIES AND VERIFICATION GRID
    # --------------------------------------------------

    prepare_state_boundaries()

    create_verification_grid()

    assign_grid_states_and_regions()

    # --------------------------------------------------
    # 5. PREPARE CATEGORICAL OUTLOOK DATA
    # --------------------------------------------------

    prepare_categorical_outlook_data()

    # --------------------------------------------------
    # 6. ASSIGN STORM REPORTS TO GRID CELLS
    # --------------------------------------------------

    assign_reports_to_grid()

    # --------------------------------------------------
    # 7. CREATE DAILY VERIFICATION TABLE
    # --------------------------------------------------

    create_daily_verification_table()

    for i in range((END_DATE - START_DATE).days + 1):

        verification_date = (
            START_DATE + datetime.timedelta(days=i)
        )

        cell_risk = assign_categorical_outlook(
            verification_date
        )

        populate_daily_verification(
            verification_date,
            cell_risk
        )

    # --------------------------------------------------
    # 8. VERIFY DAILY OBSERVATIONS
    # --------------------------------------------------

    validate_any_observations()

    # --------------------------------------------------
    # 9. CALCULATE CATEGORICAL VERIFICATION STATISTICS
    # --------------------------------------------------

    calculate_verification_statistics()

    # --------------------------------------------------
    # 10. CALCULATE REPORT DENSITY
    # --------------------------------------------------

    calculate_daily_report_density()

    create_report_density_summaries()

    validate_report_density()

    # --------------------------------------------------
    # 11. EXPORT FINAL DATA
    # --------------------------------------------------

    export_project_csvs()

    export_annual_state_csi_map()

    # --------------------------------------------------
    # 12. FINAL DATABASE SUMMARY
    # --------------------------------------------------

    print("\nDATABASE BUILD SUMMARY")
    print("=" * 55)

    for dataset_name, feature_class in TARGET_FEATURE_CLASSES.items():

        if arcpy.Exists(feature_class):

            feature_count = int(
                arcpy.management.GetCount(feature_class)[0]
            )

            print(f"{dataset_name}: {feature_count:,} features")

        else:
            print(f"{dataset_name}: no features imported")

    print(f"\nImport log: {IMPORT_LOG_PATH}")
    print(f"Run log: {LOG_PATH}")

    print("\nCOMPLETE: SPC DATABASE AND VERIFICATION PROCESS FINISHED.")

if __name__ == "__main__":
    main()