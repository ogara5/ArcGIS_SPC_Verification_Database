# SPC Outlook Verification Toolbox

## Contents

- `SPC_Verification.pyt` — ArcGIS Pro Python toolbox containing two geoprocessing tools.
- `build_spc_database.py` — ArcPy database construction and SPC outlook verification workflow.
- `plot_verification_figures.py` — Generates seasonal verification metrics and annual storm report density figures from exported CSV files.

## Requirements

- ArcGIS Pro with an ArcGIS Pro Python environment.
- ArcPy
- pandas
- NumPy
- Matplotlib
- requests
- Internet access to download SPC outlooks, storm reports, and Census boundary data.

The toolbox and its supporting Python scripts must remain in the same directory.

## Installation

1. Download or clone this repository.
2. Extract the files into a directory on your computer.
3. Open ArcGIS Pro.
4. Open the Catalog pane.
5. Right-click **Toolboxes**, select **Add Toolbox**, and navigate to `SPC_Verification.pyt`.

The toolbox will appear in the Catalog pane with two available tools.

## Running the Program

The tools should be run in the following order:

1. **Build SPC Verification Database**
2. **Generate Verification Figures**

### Tool 1 — Build SPC Verification Database

This tool downloads and processes the source data, builds the geodatabase, calculates verification statistics and report density, exports CSV summaries, and generates the annual state CSI map.

**Parameters:**

| Parameter | Description |
|---|---|
| Project Output Folder | Directory where the geodatabase, downloaded data, logs, and outputs will be stored. |
| Start Date | First SPC outlook date included in the verification period. |
| End Date | Last SPC outlook date included in the verification period. |
| Rebuild Existing Geodatabase | If enabled, deletes and rebuilds the existing `SPC_Verification.gdb` in the selected project folder. |

The tool automatically creates the required project directories, including:

- `Raw_Data/`
- `Logs/`
- `Outputs/`
- `SPC_Verification.gdb`

The builder downloads and imports the required datasets, prepares the verification grid, assigns storm reports to grid cells, calculates verification statistics, and summarizes report density.

**Important considerations:**

- Use a short date range initially to test the workflow.
- For the intended 2025 annual analysis, use January 1, 2025, through December 31, 2025.
- The annual state CSI map requires a single-calendar-year date range. For meaningful annual state verification statistics, use the complete calendar year.
- Enabling the rebuild option deletes the existing geodatabase and its contents. Leave it unchecked when continuing with an existing database and import log.

### Tool 2 — Generate Verification Figures

This tool generates the final figures using the CSV files exported by Tool 1.

**Parameters:**

| Parameter | Description |
|---|---|
| Input Folder | Directory containing `Seasonal_Verification_Summary.csv` and `Report_Density_Summary.csv`. |
| Output Folder | Directory where the generated PNG figures will be saved. |

The tool produces:

- `Seasonal_Verification_Metrics.png`
- `Annual_CONUS_Report_Density_2025.png`

Both figures are exported at 300 DPI.

The annual state CSI map is generated separately by Tool 1 and saved in the database project's `Outputs/` directory.

**Note:** The report density figure currently uses the 2025 annual CONUS summary for ANY hazard, matching the project's final poster analysis.

## Output Structure

After running both tools, the project directory will contain a structure similar to:

```text
Project_Folder/
│
├── SPC_Verification.gdb/
│
├── Raw_Data/
│   ├── Outlooks/
│   ├── Reports/
│   └── Boundaries/
│
├── Logs/
│   └── database_build.log
│
└── Outputs/
    ├── Verification_Statistics.csv
    ├── Seasonal_Verification_Summary.csv
    ├── Report_Density_Summary.csv
    ├── Annual_State_CSI_ANY_SLGTplus_2025.png
    ├── Seasonal_Verification_Metrics.png
    └── Annual_CONUS_Report_Density_2025.png
```

## AI Use Disclosure

Generative AI (ChatGPT) was used as a supplementary development and troubleshooting resource during this project. It assisted with Python code debugging, ArcPy workflow development, ArcGIS Pro Python toolbox configuration, and documentation, including in writing this README to streamline the documentation process.

**Example prompt (representative):**

"Help me convert my existing ArcPy SPC outlook verification script into an ArcGIS Pro Python toolbox. Review the existing code and help identify the changes needed to make the workflow configurable through toolbox parameters while preserving its existing functionality."

**How AI-generated suggestions were used and modified:**

AI-generated suggestions were reviewed and adapted to the existing project structure rather than implemented without evaluation. Suggested code changes were integrated into the existing scripts, adjusted to match the project's variable names, geodatabase structure, and processing requirements, and tested in the ArcGIS Pro Python environment to check functionality and test errors. For example, when converting the verification script to be compatible with the Python toolbox, Matplotlib's figure-generation imports required additional modifications to work with the version in ArcGIS. The final implementation was tested and corrected through repeated toolbox runs.

The project design, data processing decisions, verification methodology, interpretation of results, and evaluation of outputs remained under the student's direction. AI was used as an assistance tool rather than as a substitute for understanding or validating the code.

## Notes

- Keep `SPC_Verification.pyt`, `build_spc_database.py`, and `plot_verification_figures.py` together in the same directory.
- Ensure internet access is available when building the database.
- Run Tool 1 before Tool 2 because the plotting tool depends on the CSV exports.
- A complete calendar-year run is recommended for the final 2025 annual analysis, the seasonal and annual verification metrics will not run until a full year's worth of data is present. It takes about 2 hours for Tool 1 to process one calendar year.
