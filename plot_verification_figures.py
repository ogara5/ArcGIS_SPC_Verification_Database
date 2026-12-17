"""Create poster figures from the SPC verification CSV exports."""
from pathlib import Path

import matplotlib

from matplotlib.figure import Figure

from matplotlib.backends.backend_agg import FigureCanvasAgg

import numpy as np

import pandas as pd


def generate_figures(input_dir, output_dir):
    """Generate seasonal verification and annual report-density figures."""
    input_dir = Path(input_dir).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    required_files = [
        "Seasonal_Verification_Summary.csv",
        "Report_Density_Summary.csv",
    ]
    missing = [name for name in required_files if not (input_dir / name).is_file()]
    if missing:
        raise FileNotFoundError("Required CSV file(s) not found: " + ", ".join(missing))

    seasonal = pd.read_csv(input_dir / "Seasonal_Verification_Summary.csv")
    density = pd.read_csv(input_dir / "Report_Density_Summary.csv")

    seasonal_columns = {"SEASON", "POD", "FAR", "CSI", "BIAS"}
    density_columns = {
        "GEO_LEVEL", "PERIOD_TYPE", "PERIOD", "HAZARD",
        "CAT_RISK", "AVG_REPORTS_PER_1000KM2"
    }
    if not seasonal_columns.issubset(seasonal.columns):
        raise ValueError(f"Seasonal CSV is missing columns: {sorted(seasonal_columns - set(seasonal.columns))}")
    if not density_columns.issubset(density.columns):
        raise ValueError(f"Density CSV is missing columns: {sorted(density_columns - set(density.columns))}")

    # FIGURE 1: Seasonal CONUS verification metrics
    season_order = ["DJF", "MAM", "JJA", "SON"]
    seasonal_plot = seasonal.set_index("SEASON").reindex(season_order)
    metric_names = ["POD", "FAR", "CSI", "BIAS"]
    if seasonal_plot[metric_names].isna().any().any():
        raise ValueError("Seasonal verification data are incomplete or contain undefined metrics.")

    print("SEASONAL CONUS VERIFICATION METRICS")
    print(seasonal_plot[["CSI", "POD", "FAR", "BIAS"]].round(3))

    season_colors = {"DJF": "steelblue", "MAM": "green", "JJA": "orange", "SON": "brown"}
    fig = Figure(figsize=(12, 6))
    canvas = FigureCanvasAgg(fig)
    axes = fig.subplots(2, 2)
    metrics = [
        ("CSI", "Critical Success Index (CSI)"),
        ("POD", "Probability of Detection (POD)"),
        ("FAR", "False Alarm Ratio (FAR)"),
        ("BIAS", "Frequency Bias (BIAS)"),
    ]
    for ax, (metric, title) in zip(axes.flat, metrics):
        values = seasonal_plot[metric]
        bars = ax.bar(values.index, values.values,
                      color=[season_colors[season] for season in values.index],
                      edgecolor="black", linewidth=0.5)
        ax.set_title(title, fontsize=16, weight="bold")
        ax.set_xlabel("Season", fontsize=14)
        ax.set_ylabel(metric, fontsize=14)
        ax.tick_params(axis="both", labelsize=13)
        ax.grid(axis="y", alpha=0.3)
        ax.set_axisbelow(True)
        if metric == "BIAS":
            ax.axhline(1.0, color="black", linestyle="--", linewidth=1.5, label="Unbiased (1.0)")
            ax.legend(fontsize=11)
        for bar in bars:
            height = bar.get_height()
            if np.isfinite(height):
                ax.text(bar.get_x() + bar.get_width() / 2, 0.03, f"{height:.3f}",
                        ha="center", va="bottom", fontsize=11, color="black")
    fig.suptitle("2025 Seasonal CONUS Verification Metrics (ANY, SLGT+)", fontsize=19, weight="bold")
    fig.tight_layout()
    seasonal_path = output_dir / "Seasonal_Verification_Metrics.png"
    fig.savefig(seasonal_path, dpi=300, bbox_inches="tight")

    # FIGURE 2: Annual CONUS report density by categorical risk
    plot_data = density[
        (density["GEO_LEVEL"] == "CONUS") &
        (density["PERIOD_TYPE"] == "ANNUAL") &
        (density["PERIOD"].astype(str) == "2025") &
        (density["HAZARD"] == "ANY")
    ].copy()
    risk_order = ["NONE", "TSTM", "MRGL", "SLGT", "ENH", "MDT", "HIGH"]
    if plot_data["CAT_RISK"].duplicated().any() or set(plot_data["CAT_RISK"]) != set(risk_order):
        raise ValueError("Annual CONUS report-density data are incomplete or contain duplicate risk categories.")
    plot_data = plot_data.set_index("CAT_RISK").reindex(risk_order)
    risk_colors = {
        "NONE": "lightgray", "TSTM": "lightblue", "MRGL": "green",
        "SLGT": "yellow", "ENH": "orange", "MDT": "red", "HIGH": "pink"
    }
    fig = Figure(figsize=(8, 4.5))
    canvas = FigureCanvasAgg(fig)
    ax = fig.subplots()
    x = np.arange(len(risk_order))
    for i, risk in enumerate(risk_order):
        value = plot_data.loc[risk, "AVG_REPORTS_PER_1000KM2"]
        if pd.notna(value):
            ax.bar(i, value, color=risk_colors[risk], edgecolor="black", linewidth=0.5)
            ax.text(i, value, f"{value:.4f}", ha="center", va="bottom", fontsize=9)
        else:
            ax.annotate("N/A", xy=(i, 0), xytext=(0, 10), textcoords="offset points",
                        ha="center", va="bottom", fontsize=9, color="dimgray")
    ax.set_title("2025 Annual CONUS Report Density by Categorical Risk", fontsize=15, weight="bold")
    ax.set_xlabel("SPC Categorical Risk", fontsize=12)
    ax.set_ylabel("Average Daily Reports per 1,000 km²", fontsize=12)
    ax.set_xticks(x)
    ax.set_xticklabels(risk_order)
    ax.set_xlim(-0.5, len(risk_order) - 0.5)
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", alpha=0.3)
    ax.set_axisbelow(True)
    fig.tight_layout()
    density_path = output_dir / "Annual_CONUS_Report_Density_2025.png"
    fig.savefig(density_path, dpi=300, bbox_inches="tight")

    print("FIGURES EXPORTED")
    print(seasonal_path)
    print(density_path)
    return [str(seasonal_path), str(density_path)]
