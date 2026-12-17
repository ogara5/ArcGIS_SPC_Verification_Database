# -*- coding: utf-8 -*-
"""ArcGIS Pro Python toolbox for SPC categorical outlook verification."""
import datetime
import os
import sys
import arcpy


class Toolbox(object):
    def __init__(self):
        self.label = "SPC Outlook Verification"
        self.alias = "spc_verification"
        self.tools = [BuildVerificationDatabase, GenerateVerificationFigures]


class BuildVerificationDatabase(object):
    def __init__(self):
        self.label = "Build SPC Verification Database"
        self.description = "Download SPC outlooks and storm reports, build the verification geodatabase, calculate statistics, and export the annual state CSI map and CSV summaries."
        self.canRunInBackground = False

    def getParameterInfo(self):
        project = arcpy.Parameter(displayName="Project Output Folder", name="project_folder", datatype="DEFolder", parameterType="Required", direction="Input")
        start = arcpy.Parameter(displayName="Verification Start Date", name="start_date", datatype="GPDate", parameterType="Required", direction="Input")
        end = arcpy.Parameter(displayName="Verification End Date", name="end_date", datatype="GPDate", parameterType="Required", direction="Input")
        rebuild = arcpy.Parameter(displayName="Rebuild Existing Geodatabase", name="rebuild_database", datatype="GPBoolean", parameterType="Optional", direction="Input")
        rebuild.value = False
        return [project, start, end, rebuild]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        if parameters[1].value and parameters[2].value:
            if parameters[1].value > parameters[2].value:
                parameters[2].setErrorMessage("End date must be on or after the start date.")
        return

    def execute(self, parameters, messages):

        project_dir = parameters[0].valueAsText

        start_value = parameters[1].value
        end_value = parameters[2].value

        start_date = (
            start_value.date()
            if hasattr(start_value, "date")
            else datetime.date.fromisoformat(parameters[1].valueAsText[:10])
        )

        end_date = (
            end_value.date()
            if hasattr(end_value, "date")
            else datetime.date.fromisoformat(parameters[2].valueAsText[:10])
        )

        rebuild = parameters[3].value

        arcpy.AddMessage(f"Selected output folder: {project_dir}")

        if start_date > end_date:
            raise arcpy.ExecuteError(
                "End date must be on or after the start date."
            )

        toolbox_dir = os.path.dirname(os.path.abspath(__file__))

        if toolbox_dir not in sys.path:
            sys.path.insert(0, toolbox_dir)

        import importlib
        import build_spc_database as builder

        importlib.reload(builder)

        builder.configure_toolbox_run(
            project_dir,
            start_date,
            end_date,
            rebuild
        )

        arcpy.AddMessage(
            f"Builder project directory: {builder.PROJECT_DIR}"
        )

        arcpy.AddMessage(
            f"Expected geodatabase: {builder.GDB_PATH}"
        )

        arcpy.AddMessage("Starting SPC verification database workflow...")

        builder.main()

        arcpy.AddMessage(
            "SPC verification database workflow completed."
        )

class GenerateVerificationFigures(object):
    def __init__(self):
        self.label = "Generate Verification Figures"
        self.description = "Create the seasonal CONUS verification metrics and annual CONUS report-density figures from the exported CSV files."
        self.canRunInBackground = False

    def getParameterInfo(self):
        source = arcpy.Parameter(displayName="Folder Containing Verification CSVs", name="csv_folder", datatype="DEFolder", parameterType="Required", direction="Input")
        output = arcpy.Parameter(displayName="Figure Output Folder", name="figure_folder", datatype="DEFolder", parameterType="Required", direction="Input")
        return [source, output]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        toolbox_dir = os.path.dirname(os.path.abspath(__file__))
        if toolbox_dir not in sys.path:
            sys.path.insert(0, toolbox_dir)
        import plot_verification_figures as plotter
        outputs = plotter.generate_figures(parameters[0].valueAsText, parameters[1].valueAsText)
        for output in outputs:
            arcpy.AddMessage("Created: " + output)
