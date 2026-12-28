from typing import List, Optional, Any, Tuple, Union, Callable, Literal, get_type_hints, get_origin, get_args
from enum import Enum
from dataclasses import dataclass, fields, is_dataclass, MISSING
import json
import re
from pydantic import BaseModel, Field, ConfigDict, model_validator, field_validator
from .basic import OutputFormat


_ICON_NAME_RE = re.compile(r"^[a-z0-9-]+:[a-z0-9-]+$")


class OutputType(str, Enum):
    """Types of outputs that can be rendered"""

    TEXT = "text"
    MARKDOWN = "markdown"
    DATAFRAME = "dataframe"
    FOLIUM_MAP = "folium_map"
    PANEL_DASHBOARD = "panel_dashboard"
    HTML_WIDGET = "html_widget"
    IMAGE = "image"
    JSON_DATA = "json_data"
    MIXED = "mixed"  # Multiple output types


class OutputMode(str, Enum):
    """Output mode enumeration"""

    DEFAULT = "default"  # Keep as-is (BaseModel/dataclass)
    TEXT = "text"  # Plain conversational text — markdown-free (A2A/Copilot)
    JSON = "json"  # Serialize to JSON (using orjson)
    TERMINAL = "terminal"  # Render for terminal display (using Rich)
    MARKDOWN = "markdown"  # Convert to markdown
    YAML = "yaml"  # Serialize to YAML (using yaml-rs)
    HTML = "html"  # Convert to HTML elements (using Panel)
    JINJA2 = "jinja2"  # Pass to Jinja2 template (using jinja2 templates)
    JUPYTER = "jupyter"  # Render for Jupyter notebook
    NOTEBOOK = "notebook"  # Render for Jupyter notebook
    TEMPLATE_REPORT = "template_report"  # Pass to Jinja2 template (using jinja2 templates)
    APPLICATION = "application"  # Wrap in app (Streamlit/React/Svelte/HTML+TS)
    CHART = "chart"  # Generate chart visualization
    CODE = "code"
    MAP = "map"  # Generate map visualization
    IMAGE = "image"  # render the image as a base64 embed into HTML <img>
    ECHARTS = "echarts"  # Generate ECharts visualization
    TABLE = "table"  # Generate table visualization
    CARD = "card"
    TELEGRAM = "telegram"
    MSTEAMS = "msteams"
    WHATSAPP = "whatsapp"
    SLACK = "slack"
    INFOGRAPHIC = "infographic"
    INTERACTIVE = "interactive"  # Tool-driven interactive HTML artifact (canvas); finalized to OutputMode.HTML
    SQL_ANALYSIS = "sql_analysis"  # DBA helper: QueryResponse with explanation + SQL artifact
    STRUCTURED_CHART = "structured_chart"  # Library-agnostic chart config (AppChartConfig mirror)
    STRUCTURED_TABLE = "structured_table"  # Framework-agnostic table config (FEAT-218)
    STRUCTURED_MAP = "structured_map"  # Framework-agnostic map config (FEAT-221)
    A2UI = "a2ui"  # A2UI v1.0 declarative envelope (FEAT-273)


@dataclass
class StructuredOutputConfig:
    """Configuration for structured output parsing."""

    output_type: type
    format: OutputFormat = OutputFormat.JSON
    custom_parser: Optional[Callable[[str], Any]] = None

    def get_schema(self) -> dict[str, Any]:
        """
        Extract JSON schema from output_type.
        Supports both Pydantic models and dataclasses.
        """
        # Check if it's a Pydantic model
        if hasattr(self.output_type, "model_json_schema"):
            # Pydantic v2
            return self.output_type.model_json_schema()
        elif hasattr(self.output_type, "schema"):
            # Pydantic v1
            return self.output_type.schema()

        # Check if it's a dataclass
        elif is_dataclass(self.output_type):
            return self._dataclass_to_schema(self.output_type)

        else:
            raise ValueError(f"output_type must be a Pydantic model or dataclass, " f"got {type(self.output_type)}")

    def _dataclass_to_schema(self, dc: type) -> dict[str, Any]:
        """Convert a dataclass to JSON schema."""
        type_hints = get_type_hints(dc)
        properties = {}
        required = []

        for field in fields(dc):
            field_type = type_hints.get(field.name, Any)
            field_schema = self._python_type_to_json_schema(field_type)

            # Add description from field metadata if available
            if field.metadata:
                field_schema["description"] = field.metadata.get("description", "")

            properties[field.name] = field_schema

            # Check if field is required (no default value)
            if field.default == field.default_factory == MISSING:
                required.append(field.name)

        schema = {"type": "object", "properties": properties, "required": required, "title": dc.__name__}

        # Add docstring as description if available
        if dc.__doc__:
            schema["description"] = dc.__doc__.strip()

        return schema

    def _python_type_to_json_schema(self, py_type: Any) -> dict[str, Any]:
        """Convert Python type hints to JSON schema types."""
        origin = get_origin(py_type)

        # Handle Optional types
        if origin is Union:
            args = get_args(py_type)
            if type(None) in args:
                # It's Optional[T]
                non_none_types = [t for t in args if t is not type(None)]
                if len(non_none_types) == 1:
                    return self._python_type_to_json_schema(non_none_types[0])

        # Handle List types
        if origin is list:
            item_type = get_args(py_type)[0] if get_args(py_type) else Any
            return {"type": "array", "items": self._python_type_to_json_schema(item_type)}

        # Handle Dict types
        if origin is dict:
            return {"type": "object"}

        # Basic type mappings
        type_map = {
            str: {"type": "string"},
            int: {"type": "integer"},
            float: {"type": "number"},
            bool: {"type": "boolean"},
            list: {"type": "array"},
            dict: {"type": "object"},
        }

        return type_map.get(py_type, {"type": "string"})

    def format_schema_instruction(self) -> str:
        """
        Format the schema as an instruction for the system prompt.
        """
        schema = self.get_schema()
        return f"""Respond with a valid JSON object that strictly matches the requested schema.

Schema:
```json
{json.dumps(schema, indent=2)}
```

Rules:
- Output ONLY valid JSON matching this schema
- Do not include any explanatory text before or after the JSON
- All required fields must be present
- Field types must match exactly"""


class BoundingBox(BaseModel):
    """Represents a detected object with its location and details."""

    object_id: str = Field(..., description="Unique identifier for this detection")
    brand: str = Field(..., description="Product brand (Epson, HP, Canon, etc.)")
    model: Optional[str] = Field(None, description="Product model if identifiable")
    product_type: str = Field(..., description="Type of product (printer, scanner, ink cartridge, etc.)")
    description: str = Field(..., description="Brief description of the product")
    confidence: float = Field(..., description="Confidence level (0.0 to 1.0)")
    # Simple bounding box as [x1, y1, x2, y2] normalized coordinates (0.0 to 1.0)
    bbox: List[float] = Field(
        ..., description="Bounding box coordinates [x1, y1, x2, y2] as normalized values (0.0-1.0)"
    )


class ObjectDetectionResult(BaseModel):
    """A list of all prominent items detected in the image."""

    analysis: str = Field(..., description="A detailed text analysis of the image that answers the user's prompt.")
    total_count: int = Field(..., description="Total number of products detected")
    detections: List[BoundingBox] = Field(
        default_factory=list, description="A list of bounding boxes for all prominent detected objects."
    )


class ImageGenerationPrompt(BaseModel):
    """Input schema for generating an image.

    Carries the full homologated attribute surface shared by both the Gemini
    (``generate_image``) and Imagen (``generate_images``) backends. Individual
    method kwargs always take precedence over the fields set here.
    """

    prompt: str = Field(..., description="The main text prompt describing the desired image.")
    styles: Optional[List[str]] = Field(
        default_factory=list,
        description="Optional list of styles to apply (e.g., 'photorealistic', 'cinematic', 'anime').",
    )
    model: str = Field(description="The image generation model to use.")
    negative_prompt: Optional[str] = Field(
        None, description="A description of what to avoid in the image (Imagen only)."
    )
    aspect_ratio: str = Field(default="1:1", description="The desired aspect ratio (e.g., '1:1', '16:9', '9:16').")
    resolution: Optional[str] = Field(
        default="1K", description="The desired resolution / image size (e.g., '1K', '2K', '4K')."
    )
    auto_upscale: Optional[bool] = Field(
        default=False, description="Whether to automatically upscale the generated image."
    )
    number_of_images: int = Field(default=1, ge=1, le=8, description="How many images to generate per request.")
    person_generation: str = Field(
        default="allow_adult",
        description="Person generation policy: 'allow_all', 'allow_adult', or 'dont_allow' (Imagen only).",
    )
    safety_filter_level: str = Field(
        default="BLOCK_ONLY_HIGH",
        description="Safety filter threshold (e.g., 'BLOCK_ONLY_HIGH', 'BLOCK_MEDIUM_AND_ABOVE', 'BLOCK_LOW_AND_ABOVE').",
    )
    seed: Optional[int] = Field(default=None, description="Optional seed for reproducible generation.")
    add_watermark: bool = Field(default=False, description="Whether to add a SynthID watermark (Imagen only).")
    output_mime_type: str = Field(
        default="image/png", description="Output image MIME type (e.g., 'image/png', 'image/jpeg')."
    )
    service_tier: Optional[str] = Field(
        default=None, description="Optional service tier (e.g., 'flex'); applies to the Gemini backend."
    )


class SpeakerConfig(BaseModel):
    """Configuration for a single speaker in speech generation."""

    name: str = Field(..., description="The name of the speaker in the script (e.g., 'Joe', 'Narrator').")
    voice: str = Field(..., description="The pre-built voice name to use (e.g., 'Kore', 'Puck', 'Chitose').")
    # Gender is often inferred from the voice, but can be included for clarity
    gender: Optional[str] = Field(None, description="The gender associated with the voice (e.g., 'Male', 'Female').")


class SpeechGenerationPrompt(BaseModel):
    """Input schema for generating speech from text."""

    prompt: str = Field(
        ...,
        description="The text to be converted to speech. For multiple speakers, use their names (e.g., 'Joe: Hello. Jane: Hi there.').",
    )
    speakers: List[SpeakerConfig] = Field(
        ..., description="A list of speaker configurations. Use one for a single voice, multiple for a conversation."
    )
    model: Optional[str] = Field(default=None, description="The text-to-speech model to use.")
    language: Optional[str] = Field("en-US", description="Language code for the conversation.")


class VideoGenerationPrompt(BaseModel):
    """Input schema for generating video content."""

    prompt: str = Field(..., description="The text prompt describing the desired video content.")
    number_of_videos: int = Field(default=1, description="The number of videos to generated per request.")
    model: Optional[str] = Field(
        default=None,
        description="Video model id; None uses the registry default (e.g. 'gemini-omni-1.2-flash').",
    )
    aspect_ratio: str = Field(default="16:9", description="The desired aspect ratio (e.g., '16:9', '9:16').")
    duration: Optional[int] = Field(None, description="Optional duration in seconds for the video.")
    negative_prompt: Optional[str] = Field(default="", description="A description of what to avoid in the video.")
    resolution: Optional[str] = Field(
        default=None, description="Optional resolution (e.g., '1080p', '2K'); leave unset for models that reject it."
    )
    smoothing: Optional[bool] = Field(
        default=False, description="Whether to apply frame rate smoothing to the generated video."
    )
    seed: Optional[int] = Field(default=None, description="Optional seed for reproducible generation.")
    include_audio: bool = Field(default=True, description="Whether to include generated audio.")


class SentimentAnalysis(BaseModel):
    """Structured sentiment analysis response."""

    sentiment: Literal["positive", "negative", "neutral", "mixed"] = Field(
        description="Overall sentiment classification"
    )
    confidence_level: float = Field(ge=0.0, le=1.0, description="Confidence level as decimal between 0 and 1")
    emotional_indicators: List[str] = Field(description="List of words/phrases that indicate emotional content")
    reason: str = Field(description="Explanation of the sentiment analysis")


class ProductReview(BaseModel):
    """Structured product review response."""

    product_id: str = Field(..., description="Unique identifier for the product being reviewed")
    product_name: str = Field(..., description="Name of the product being reviewed")
    review_text: str = Field(..., description="The text of the product review")
    rating: float = Field(..., description="Rating given to the product")
    sentiment: Literal["positive", "negative", "neutral"] = Field(..., description="Sentiment of the review")
    key_features: list[str] = Field(..., description="Key features highlighted in the review")


# ── FEAT-215: Structured Chart Output ────────────────────────────────────────

ChartType = Literal[
    "bar",
    "horizontalBar",
    "line",
    "area",
    "scatter",
    "pie",
    "donut",
    "radar",
    "map",
    "gauge",
    "funnel",
    "waterfall",
    "heatmap",
    "treemap",
]
"""Supported chart types for StructuredChartConfig (FEAT-527 added gauge,
funnel, waterfall, heatmap, treemap for A2UI/infographic parity)."""

XAxisMode = Literal["category", "time"]
"""X-axis mode: 'category' for categorical labels, 'time' for ISO 8601 date strings."""


#: The marks a series may take in a combination, and the scales it may sit
#: on. Spelled as literals rather than free strings so the JSON Schema --
#: derived from this class by construction -- REFUSES "Bar" or "Right".
#: Untyped, those validated and then degraded silently: `chartTypeMap["Bar"]`
#: is undefined and `_SERIES_TYPE.get("Bar", ...)` falls back, so the chart
#: came out wrong with no error anywhere.
SeriesMark = Literal["bar", "line", "area"]
SeriesAxis = Literal["left", "right"]


class ToneThresholds(BaseModel):
    """Tone thresholds shared by KPICard, Chart and the ``threshold`` cell format (FEAT-950 D11).

    ``goodAt``/``warnAt`` are compared against the raw value as sent; their
    order must suit ``direction`` (checked by the catalog validator, not here).
    """

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    good_at: float = Field(..., alias="goodAt")
    warn_at: float = Field(..., alias="warnAt")
    direction: Literal["higher", "lower"]


class ChartCenterText(BaseModel):
    """Centre label of a donut chart (FEAT-950)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    value: Optional[str] = Field(
        default=None,
        max_length=16,
        description="'total' (the sum of the slices) or a short literal.",
    )
    caption: Optional[str] = Field(default=None, max_length=32, description="Small caption under the value.")


class ChartSeriesStyle(BaseModel):
    """Per-series line style of a Chart (FEAT-977 D5)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    line: Literal["solid", "dashed", "dotted"] = Field(default="solid", description="Line dash of the series.")


class StructuredChartConfig(BaseModel):
    """Library-agnostic chart configuration mirroring the frontend AppChartConfig.

    Accepts data rows on input (for column validation), but the renderer excludes
    the ``data`` field from the serialized output — rows are routed to
    ``response.data`` instead (see StructuredChartRenderer).

    Attributes:
        type: Chart type (e.g. "bar", "line", "map").
        x: Categorical/label column name.
        y: One or more value column names (multi-series).
        stacked: Whether to stack series (bar/area/line).
        trendline: Whether to render a trend line.
        split_series: Render each y series as a separate chart.
        show_legend: Whether to display the chart legend.
        x_axis_mode: Axis scale — "category" or "time" (ISO 8601 strings required).
        palette: Optional list of hex colour strings.
        color_by_sign: Colour bars/points by positive/negative value.
        negative_color: Hex colour for negative values when colorBySign is True.
        map_name: GeoJSON map identifier (required when type="map").
        data: Flat row list — INPUT-ONLY; excluded from output by the renderer.
        layout: "full" or "half" width hint (FEAT-527).
        series_types: Per-series mark, parallel to ``y``. This is what lets a
            chart be a combination — bars for the counts and a line for the
            one series that is read as a shape rather than a quantity. An
            entry that is absent or null means the chart's own ``type``.
        series_axes: Per-series axis, parallel to ``y``: "left" (the default)
            or "right". A combination usually needs it — a completion RATE
            plotted against the same scale as a count of events sits flat on
            the floor of the chart and shows nothing. Declaring it beats
            leaving a renderer to guess which series share a scale.
        category_order: Category values in colour-assignment order (theme categorical
            role; the first 8 are coloured, the rest 'Others').
        neutral_values: Category values drawn in the theme's neutral colour.
        legend_position: Legend placement, "bottom" or "right".
        series_domain: Colour domain (a category column name) the series belong to.
        tone: Single theme hue for a chart without per-category colours:
            "primary", "neutral", "positive" or "negative".
        legend_values: Values shown next to each legend entry: "value", "pct" or
            "value-pct".
        target_field: Variant "thermometer": column with each category's target, in
            the unit of ``y``.
        category_header: Variant "thermometer": draw the x labels as a descriptive bar
            above the tubes.
        target_strip: Variant "thermometer": Target / Delta strip under the tubes;
            needs ``target_field``.
        icon_map: Variant "tiles": x value to icon name ('<prefix>:<name>').
        default_icon: Variant "tiles": icon for values missing from ``icon_map``.
        total_tile: Variant "tiles": add a highlighted total tile; a string sets its
            label.
    """

    model_config = ConfigDict(populate_by_name=True)

    type: ChartType = Field(..., description="Chart type")
    x: str = Field(..., description="Categorical/label column name")
    y: List[str] = Field(..., description="One or more value column names (multi-series)")
    stacked: Optional[bool] = Field(default=None, description="Stack series")
    trendline: Optional[bool] = Field(default=None, description="Show trend line")
    split_series: Optional[bool] = Field(
        default=None,
        alias="splitSeries",
        description="Render each y series as a separate chart",
    )
    show_legend: Optional[bool] = Field(
        default=None,
        alias="showLegend",
        description="Display chart legend",
    )
    x_axis_mode: Optional[XAxisMode] = Field(
        default=None,
        alias="xAxisMode",
        description="Axis scale: 'category' or 'time'",
    )
    series_types: Optional[List[Optional[SeriesMark]]] = Field(
        default=None,
        alias="seriesTypes",
        description=(
            "Per-series mark, parallel to `y` ('bar' | 'line' | 'area'). "
            "A null or missing entry means the chart's own `type`. This is "
            "how a chart becomes a combination: bars for the counts, a line "
            "for the series read as a shape."
        ),
    )
    y_axis_labels: Optional[List[Optional[str]]] = Field(
        default=None,
        alias="yAxisLabels",
        description=(
            "Axis names, parallel to the axes: [left, right]. `yAxisLabel` "
            "names one axis, which is enough until a chart has two — and a "
            "combination always does. An unnamed right-hand scale running 0 "
            "to 80 beside counts of events is a number nobody can read."
        ),
    )
    series_axes: Optional[List[Optional[SeriesAxis]]] = Field(
        default=None,
        alias="seriesAxes",
        description=(
            "Per-series axis, parallel to `y` ('left' | 'right'). Default "
            "left. A rate and a count do not share a scale: without a second "
            "axis the rate sits flat on the floor of the chart."
        ),
    )
    palette: Optional[List[str]] = Field(
        default=None,
        description="Optional list of hex colour strings",
    )
    color_by_sign: Optional[bool] = Field(
        default=None,
        alias="colorBySign",
        description="Colour bars/points by positive/negative value",
    )
    negative_color: Optional[str] = Field(
        default=None,
        alias="negativeColor",
        description="Hex colour for negative values when colorBySign is True",
    )
    positive_color: Optional[str] = Field(
        default=None,
        alias="positiveColor",
        description="Hex colour for positive values when colorBySign is True",
    )
    x_axis_label: Optional[str] = Field(
        default=None,
        alias="xAxisLabel",
        description="Human-readable x-axis display label (overrides column name)",
    )
    y_axis_label: Optional[str] = Field(
        default=None,
        alias="yAxisLabel",
        description="Human-readable y-axis display label",
    )
    layout: Optional[Literal["full", "half"]] = Field(
        default=None,
        description=(
            "Layout hint for the frontend renderer. 'half' marks the chart as "
            "half-width so consecutive half-width charts render side-by-side; "
            "omit or set to 'full' for full-width rendering (FEAT-527)."
        ),
    )
    map_name: Optional[str] = Field(
        default=None,
        alias="mapName",
        description="GeoJSON map name (frontend-validated, free-form; required for type='map')",
    )
    title: Optional[str] = Field(
        default=None,
        description="Short chart title (≤1 line) shown as the card header.",
    )
    description: Optional[str] = Field(
        default=None,
        description=(
            "One short paragraph (natural language) summarizing the chart's key "
            "takeaway; shown as the message text alongside the chart."
        ),
    )
    data: List[dict] = Field(
        default_factory=list,
        description=(
            "Optional: the rows to chart, as a list of flat dicts whose keys "
            "include the x and y column names. When omitted, the renderer uses "
            "the DataFrame the agent computed (injected into response.data) as "
            "the data source instead — see StructuredChartRenderer."
        ),
    )
    data_variable: Optional[str] = Field(
        default=None,
        alias="dataVariable",
        description=(
            "The name of the pandas DataFrame variable you created in a tool "
            "(e.g. 'expense_breakdown') that holds the rows to chart. ALWAYS set "
            "this to the variable that contains the chart data. It is REQUIRED "
            "when the turn produced more than one DataFrame, so the system knows "
            "which one to use; x and y must be columns of that DataFrame."
        ),
    )
    center_text: Optional[ChartCenterText] = Field(
        default=None,
        alias="centerText",
        description="Centre label of a `donut` chart only; ignored by every other type and variant.",
    )
    end_labels: Optional[Union[bool, Literal["value", "value-pct"]]] = Field(
        default=None,
        alias="endLabels",
        description="Value labels at the bar ends of a horizontalBar: true, 'value' or 'value-pct'.",
    )
    rank: Optional[bool] = Field(default=None, description="Draw the first bar in the accent colour.")
    thresholds: Optional[ToneThresholds] = Field(
        default=None,
        description="Colours bars or gauge bands by tone (goodAt / warnAt / direction).",
    )
    variant: Optional[Literal["half", "split", "ranked", "minibars", "dots", "thermometer", "tiles"]] = Field(
        default=None,
        description=(
            "'half' = half gauge (gauge only), 'split' = segmented bar, 'ranked' = top-N list, "
            "'tiles' = one tile per x (sum of y) with an icon; the only variant that emits pointClick. "
            "A chart with any other variant emits no point clicks."
        ),
    )
    limit: Optional[int] = Field(default=None, ge=1, description="Top-N for the `ranked` variant.")
    value_format: Optional[Literal["number", "currency", "percent"]] = Field(
        default=None,
        alias="valueFormat",
        description="Meaning of the y values for axis, tooltip and labels; percent values are ratios (0.05 = 5%).",
    )
    notation: Optional[Literal["full", "compact"]] = Field(
        default=None,
        description="Default full. compact: >= 1M -> 2 decimals + M, >= 1K -> 1 decimal + K; percent never compacted.",
    )
    sign_display: Optional[Literal["auto", "always"]] = Field(
        default=None,
        alias="signDisplay",
        description="Default auto. always: positive values carry '+', for variance charts.",
    )
    point_labels: Optional[Union[bool, Literal["last", "value-pct"]]] = Field(
        default=None, alias="pointLabels", description="Value label on every point (true) or only the last ('last')."
    )
    series_styles: Optional[dict[str, ChartSeriesStyle]] = Field(
        default=None, alias="seriesStyles", description="Per y column style, e.g. {'budget': {'line': 'dashed'}}."
    )
    color_by: Optional[Literal["series", "category"]] = Field(
        default=None, alias="colorBy", description="Default series. category: one palette colour per x category."
    )
    category_order: Optional[List[str]] = Field(
        default=None, alias="categoryOrder", max_length=64, description="Category/series values in colour-assignment order."
    )
    neutral_values: Optional[List[str]] = Field(
        default=None, alias="neutralValues", max_length=8, description="Values drawn in the theme's neutral colour."
    )
    legend_position: Optional[Literal["bottom", "right"]] = Field(
        default=None, alias="legendPosition", description="Legend below (default) or right of the chart."
    )
    series_domain: Optional[str] = Field(
        default=None,
        alias="seriesDomain",
        description="Category column the y series come from (colour domain of the series), e.g. worker_type.",
    )
    tone: Optional[Literal["primary", "neutral", "positive", "negative"]] = Field(
        default=None, description="Colour role of a single-series, non-category chart (default primary)."
    )
    legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(
        default=None, alias="legendValues", description="Pie/donut legend rows: value, pct or value-pct."
    )
    target_field: Optional[str] = Field(
        default=None,
        alias="targetField",
        description="variant 'thermometer': column with each category's target, same unit as y (ratio when percent).",
    )
    category_header: Optional[bool] = Field(
        default=None,
        alias="categoryHeader",
        description="variant 'thermometer': draw the x labels as a descriptive bar above the tubes.",
    )
    target_strip: Optional[bool] = Field(
        default=None,
        alias="targetStrip",
        description="variant 'thermometer': Target / Delta strip under the tubes; needs targetField.",
    )
    icon_map: Optional[dict[str, str]] = Field(
        default=None,
        alias="iconMap",
        max_length=64,
        description="variant 'tiles': x value -> icon name '<prefix>:<name>', e.g. 'lucide:briefcase'.",
    )
    default_icon: Optional[str] = Field(
        default=None,
        alias="defaultIcon",
        pattern=r"^[a-z0-9-]+:[a-z0-9-]+$",
        description="variant 'tiles': icon for values missing from iconMap.",
    )
    total_tile: Optional[Union[bool, str]] = Field(
        default=None,
        alias="totalTile",
        description="variant 'tiles': add a highlighted total tile; a string sets its label.",
    )

    @field_validator("icon_map")
    @classmethod
    def _check_icon_map_names(cls, v: Optional[dict[str, str]]) -> Optional[dict[str, str]]:
        """Every ``iconMap`` value must be an icon name ``<prefix>:<name>`` (icon names only, never colours)."""
        if v is None:
            return v
        for key, icon in v.items():
            if not _ICON_NAME_RE.match(icon):
                raise ValueError(f"iconMap[{key!r}] must match '<prefix>:<name>' (lowercase), got {icon!r}")
        return v

    @field_validator("data", mode="before")
    @classmethod
    def _normalize_data_orientation(cls, v):
        """Accept any pandas-style orientation for ``data`` and coerce to records.

        The LLM serializes the DataFrame inconsistently — sometimes as a list of
        row dicts (``records``), sometimes as ``split`` orientation
        ``{"columns": [...], "data": [[...], ...]}``, sometimes as the default
        ``{col: {idx: val}}``. Only ``records`` matches ``List[dict]``; the others
        used to fail validation and trigger a slow (~13s) reformat call. Normalize
        them here so the chart pipeline is resilient to the serialization shape.

        Args:
            v: The raw ``data`` value from the LLM (list or dict orientation).

        Returns:
            A list of row dicts, or the value unchanged when already a list / not
            a recognized orientation (lets normal validation handle it).
        """
        if not isinstance(v, dict):
            return v
        # 'split'/'tight' orientation: {"columns": [...], "data"|"rows"|"values": [[...]]}.
        # The values key varies by serializer/LLM ('data' is pandas-canonical, but
        # models also emit 'rows' or 'values'); accept any of them.
        cols = v.get("columns")
        rows = v.get("data")
        if rows is None:
            rows = v.get("rows")
        if rows is None:
            rows = v.get("values")
        if isinstance(cols, list) and isinstance(rows, list):
            return [dict(zip(cols, r, strict=False)) if isinstance(r, (list, tuple)) else r for r in rows]
        # pandas default 'dict' orientation: {col: {row_idx: value}}
        if v and all(isinstance(col_vals, dict) for col_vals in v.values()):
            indices = list(next(iter(v.values())).keys())
            return [{col: col_vals.get(idx) for col, col_vals in v.items()} for idx in indices]
        # A single row dict → wrap as one-row list
        return [v]

    @model_validator(mode="after")
    def _validate_chart_constraints(self) -> "StructuredChartConfig":
        """Validate the map-name requirement only.

        We deliberately do NOT reject configs whose ``x``/``y`` don't match the
        embedded data columns. The LLM frequently names semantic axes
        (``x="expense_category"``) that differ from the keys it actually embeds,
        and it delivers data through several paths (embedded rows, a python
        variable, or a materialized dataset). Raising here forced a slow
        reformat call and — worse — pre-empted ``StructuredChartRenderer``, which
        is responsible for reconciling x/y against whatever rows are available.
        So the only hard constraint left is the map-name requirement; column
        alignment is handled downstream by the renderer.

        Returns:
            The validated StructuredChartConfig instance.

        Raises:
            ValueError: When type='map' and mapName is absent.
        """
        if self.type == "map" and not self.map_name:
            raise ValueError("type='map' requires 'mapName'")
        return self


# ── FEAT-218: Structured Table Output Mode ─────────────────────────────────────


class TableColumn(BaseModel):
    """Per-column contract for a structured table output.

    Carries the minimum information a frontend grid library needs to
    render a column correctly: the key name, its storage type, a human
    label, and an optional display-format hint.

    Attributes:
        name: Column key — must match a key in every data row dict.
        type: Storage type vocabulary: ``string`` | ``integer`` | ``number`` |
            ``boolean`` | ``date`` | ``datetime`` | ``time`` | ``duration`` | ``any``.
        title: Human-readable column label (defaults to ``name`` as-is; the
            renderer may refine it via a narrow LLM pass).
        format: Optional display hint for ambiguous columns:
            ``currency`` | ``percent`` | ``email`` | ``uri`` | ``enum`` |
            ``id`` | ``code``.
            This is a *hint* for the frontend — it does NOT change the base
            storage type.
    """

    name: str = Field(..., description="Column key (matches a key in data rows)")
    type: str = Field(
        ...,
        description=("Storage type: string | integer | number | boolean" " | date | datetime | time | duration | any"),
    )
    title: str = Field(..., description="Human-readable column label")
    format: Optional[str] = Field(
        default=None,
        description=("Optional display hint: currency | percent | email | uri | enum | id | code"),
    )


class StructuredTableConfig(BaseModel):
    """Framework-agnostic table configuration for FEAT-218.

    Accepts data rows on input (for column-name validation), but the renderer
    excludes the ``data`` field from the serialized output — rows are routed
    to ``response.data`` instead (mirroring ``StructuredChartConfig``).

    Attributes:
        columns: Per-column contract list (name / type / title / optional format).
        data: Flat row list — INPUT-ONLY; excluded from ``output``,
            routed to ``response.data`` by the renderer.
        explanation: Optional prose description of how the table was derived
            (reused from the producing agent; absent → omitted).
        total_rows: Total number of rows before truncation (set when data
            originates from a larger dataset).
        truncated: ``True`` when the dataset was capped at ``row_limit``
            and rows were dropped.
    """

    model_config = ConfigDict(populate_by_name=True)

    columns: List[TableColumn] = Field(..., description="Per-column contract (name / type / title / format)")
    data: List[dict] = Field(
        default_factory=list,
        description=(
            "Flat data rows; INPUT-ONLY — excluded from ``output``, " "routed to response.data by the renderer."
        ),
    )
    explanation: Optional[str] = Field(
        default=None,
        description="Prose description of how the table was derived (best-effort).",
    )
    total_rows: Optional[int] = Field(
        default=None,
        description="Total row count before any truncation.",
    )
    truncated: bool = Field(
        default=False,
        description="True when the dataset was capped at row_limit.",
    )

    @model_validator(mode="after")
    def _validate_column_names(self) -> "StructuredTableConfig":
        """Validate that every declared column name exists in the data rows.

        When ``data`` is non-empty, every ``column.name`` must appear as a key
        in ``data[0]``.  This mirrors the ``StructuredChartConfig`` x/y column
        presence check.

        Returns:
            The validated ``StructuredTableConfig`` instance.

        Raises:
            ValueError: When a ``column.name`` is absent from ``data[0].keys()``
                and ``data`` is non-empty.
        """
        if self.data:
            cols = set(self.data[0].keys())
            missing = [c.name for c in self.columns if c.name not in cols]
            if missing:
                raise ValueError(f"column names not present in data rows: {missing}")
        return self


# ── FEAT-221: Structured Map Output Mode ──────────────────────────────────────


class MapColumn(BaseModel):
    """Per-column contract for a map layer (same vocabulary as TableColumn).

    Carries the minimum information a frontend map library needs to
    render a column correctly: the key name, its storage type, a human
    label, and an optional display-format hint.

    Attributes:
        name: Column key — must match a key in every data row dict /
            feature.properties.
        type: Storage type vocabulary: ``string`` | ``integer`` | ``number`` |
            ``boolean`` | ``date`` | ``datetime`` | ``time`` | ``duration`` | ``any``.
        title: Human-readable column label (defaults to ``name`` as-is; the
            renderer may refine it via a narrow LLM pass).
        format: Optional display hint for ambiguous columns:
            ``currency`` | ``percent`` | ``email`` | ``uri`` | ``enum`` |
            ``id`` | ``code``.
            This is a *hint* for the frontend — it does NOT change the base
            storage type.
    """

    name: str = Field(..., description="Column key (matches a key in data rows / feature.properties)")
    type: str = Field(
        ...,
        description=("Storage type: string | integer | number | boolean" " | date | datetime | time | duration | any"),
    )
    title: str = Field(..., description="Human-readable column label")
    format: Optional[str] = Field(
        default=None,
        description=("Optional display hint: currency | percent | email | uri | enum | id | code"),
    )


class MapAggregateHue(BaseModel):
    """Dominant-category rule of an aggregated region layer (FEAT-985 D6)."""

    field: str = Field(..., description="Category column of the rows; the region takes the value with the largest weight.")
    weight: Optional[str] = Field(default=None, description="Numeric column summed per category; None = row count.")


class MapAggregateMeasure(BaseModel):
    """One aggregated region property (FEAT-985 D6)."""

    aggregate: Literal["sum", "ratio", "countDistinct"] = Field(..., description="sum | ratio (Σnum/Σden) | countDistinct.")
    field: Optional[str] = Field(default=None, description="sum / countDistinct: the row column.")
    numerator: Optional[str] = Field(default=None, description="ratio: column summed above the line.")
    denominator: Optional[str] = Field(default=None, description="ratio: column summed below the line.")


class MapLayerAggregate(BaseModel):
    """Region layers: group the (filtered) rows by regionField into hue + measures (FEAT-985 D6)."""

    hue: Optional[MapAggregateHue] = Field(default=None, description="Dominant category per region.")
    measures: dict[str, MapAggregateMeasure] = Field(
        default_factory=dict, description="Aggregated property name -> measure."
    )


class MapSplitField(BaseModel):
    """One band of a split-fill region (FEAT-985 D15)."""

    field: str = Field(..., description="Numeric column; the band width is its share of the region's sum.")
    label: str = Field(..., max_length=40, description="Band label; its colour comes from the splitDomain domain.")


class MapLayer(BaseModel):
    """One layer per dataset — data schema + presentation schema (FEAT-221).

    Attributes:
        layer: Leaflet layer id / GeoJSON source discriminator.
        columns: Per-column contract for this layer (name / type / title / format).
        tooltip_template: Python ``str.format_map`` template applied client-side
            over ``feature.properties`` (compact, G8 — no per-element strings).
        label_field: Property key used for the marker label.
        data_shape: Per-layer data payload shape: ``"geojson"`` passes features
            through; ``"rows"`` flattens to canonical row dicts (G6).
        total_count: Per-dataset true count before capping (G10).
        capped: True when the per-dataset result was truncated at the hard cap.
        geodesic: Whether the executed path was geodesic (True) or
            spherical-approximate (False). Sourced from ``SpatialLayerResult``.
        marker_color: Optional marker/pin color for every feature in this layer,
            derived from the user's request (piggyback — no extra LLM call). A
            canonical CSS color name (e.g. ``"red"``, ``"blue"``) or a hex string
            (e.g. ``"#1f77b4"``). ``None`` = the frontend uses its default marker
            color.
        label: Display name of the layer (legend, layer control); default is ``layer``.
        category_order: ``color_field`` values in colour-assignment order (theme
            categorical role; the first 8 are coloured, the rest 'Others').
        neutral_values: ``color_field`` values drawn in the theme's neutral colour.
        intensity_field: Region layers with ``color_field``: numeric 0..1 column
            lightening or darkening each region's hue.
        marker_shape: Point marker shape, "dot" or "flag".
        toggle: List the layer in the map's layer control.
        visible: Initial visibility of a toggle layer; default true.
        aggregate: Region layers: group the filtered rows by ``region_field`` into a
            hue and measures.
        tone: Single hue of a region layer without ``color_field``/``split_fields``
            (theme role).
        split_fields: Insets framings: vertical bands per region, widths proportional
            to these numeric fields.
        split_domain: Colour domain (a category column name) of the band labels.
    """

    model_config = ConfigDict(populate_by_name=True)

    layer: str = Field(..., description="Leaflet layer id / GeoJSON source discriminator.")
    columns: List[MapColumn] = Field(..., description="Per-column contract (name / type / title / format)")
    tooltip_template: Optional[str] = Field(
        default=None,
        alias="tooltipTemplate",
        description="str.format_map template for client-side tooltip rendering.",
    )
    label_field: Optional[str] = Field(
        default=None,
        alias="labelField",
        description="Property key used for the marker label.",
    )
    data_shape: Literal["geojson", "rows"] = Field(
        default="geojson",
        alias="dataShape",
        description="Per-layer data payload shape: geojson or rows.",
    )
    total_count: int = Field(
        default=0,
        alias="totalCount",
        description="Per-dataset true count before capping.",
    )
    capped: bool = Field(
        default=False,
        description="True when the per-dataset result was truncated at the hard cap.",
    )
    geodesic: Optional[bool] = Field(
        default=None,
        description="True = geodesic path; False = spherical-approx. From SpatialLayerResult.",
    )
    marker_color: Optional[str] = Field(
        default=None,
        alias="markerColor",
        description=(
            "Optional marker/pin color for this layer (CSS color name or hex). "
            "Derived from the user's request; None = frontend default."
        ),
    )
    size_field: Optional[str] = Field(
        default=None, alias="sizeField", description="Numeric column sizing each marker (radius ~ sqrt(value))."
    )
    color_field: Optional[str] = Field(
        default=None,
        alias="colorField",
        description="Categorical column colouring each marker; the renderer adds a legend.",
    )
    regions: Optional[Literal["us-states", "ca-provinces"]] = Field(
        default=None, description="Renderer-provided region geometry; rows join by regionField."
    )
    region_field: Optional[str] = Field(
        default=None,
        alias="regionField",
        description=(
            "Column with the region code or name (USPS code / state name; CA postal abbreviation / province name)."
        ),
    )
    value_field: Optional[str] = Field(
        default=None, alias="valueField", description="Numeric column filling each region on a sequential scale."
    )
    color_scale: Optional[Literal["blues", "heat"]] = Field(
        default=None, alias="colorScale", description="Sequential palette for valueField; renderer default 'blues'."
    )
    label: Optional[str] = Field(
        default=None, description="Display name of the layer (legend, layer control); default = layer."
    )
    category_order: Optional[List[str]] = Field(
        default=None,
        alias="categoryOrder",
        max_length=64,
        description="colorField values in colour-assignment order (theme categorical role; first 8 coloured, rest 'Others').",
    )
    neutral_values: Optional[List[str]] = Field(
        default=None,
        alias="neutralValues",
        max_length=8,
        description="colorField values drawn in the theme's neutral colour (no categorical slot).",
    )
    intensity_field: Optional[str] = Field(
        default=None,
        alias="intensityField",
        description="Region layers with colorField: numeric 0..1 column lightening/darkening each region's hue.",
    )
    marker_shape: Optional[Literal["dot", "flag"]] = Field(
        default=None, alias="markerShape", description="Point marker shape; renderer default 'dot'."
    )
    toggle: Optional[bool] = Field(default=None, description="List the layer in the map's layer control (checkbox).")
    visible: Optional[bool] = Field(default=None, description="Initial visibility of a toggle layer; default true.")
    aggregate: Optional[MapLayerAggregate] = Field(
        default=None, description="Region layers: group the (filtered) rows by regionField into hue + measures."
    )
    tone: Optional[Literal["primary", "positive", "negative"]] = Field(
        default=None, description="Single hue of a region layer without colorField/splitFields (theme role)."
    )
    split_fields: Optional[List[MapSplitField]] = Field(
        default=None,
        alias="splitFields",
        min_length=2,
        max_length=4,
        description="Insets framings: vertical bands per region, widths proportional to these numeric fields.",
    )
    split_domain: Optional[str] = Field(
        default=None, alias="splitDomain", description="Colour domain (a category column name) of the band labels."
    )


class MapViewport(BaseModel):
    """Map viewport hints — computed from feature bounds (FEAT-221).

    Attributes:
        bbox: [min_lng, min_lat, max_lng, max_lat] bounding box.
        center: (lat, lng) optional center — frontend may derive from bbox.
        zoom: Optional zoom-level hint.
    """

    bbox: Optional[List[float]] = Field(
        default=None,
        description="[min_lng, min_lat, max_lng, max_lat] bounding box.",
    )
    center: Optional[Tuple[float, float]] = Field(
        default=None,
        description="(lat, lng) optional center — frontend may derive from bbox.",
    )
    zoom: Optional[int] = Field(
        default=None,
        description="Optional zoom-level hint.",
    )


class MapQuery(BaseModel):
    """Echoed spatial filter query — carries the originating search parameters (FEAT-221).

    Attributes:
        point: (lat, lng) echoed from ``SpatialFilterSpec.point``.
        radius: Search radius.
        unit: Distance unit.
    """

    point: Tuple[float, float] = Field(
        ...,
        description="(lat, lng) in decimal degrees — echoed from SpatialFilterSpec.",
    )
    radius: float = Field(..., description="Search radius.")
    unit: Literal["mi", "km", "m"] = Field(..., description="Distance unit: mi, km, or m.")


class StructuredMapConfig(BaseModel):
    """Framework-agnostic map configuration for FEAT-221.

    Mirrors ``StructuredTableConfig``/``StructuredChartConfig`` — accepts data
    on input (for column-name validation), but the renderer excludes the ``data``
    field from the serialized output and routes per-layer payloads to
    ``response.data`` instead.

    Attributes:
        layers: One ``MapLayer`` per dataset with data-schema + presentation hints.
        data: Flat tabular rows — INPUT-ONLY; excluded from ``output``,
            routed to ``response.data`` by the renderer.
        datasets: Per-layer GeoJSON/rows payloads — INCLUDED in ``output``
            (unlike ``data``); stripped from the FEAT-224 artifact definition
            to keep chat storage lean.
        viewport: Viewport hints (bbox + optional center/zoom).
        query: Echoed ``SpatialFilterSpec`` parameters (point / radius / unit).
        base_layer: Optional base-tile/style hint for the frontend (e.g. an OSM
            tile URL template or a Mapbox style id).
        title: Short map title.
        description: Short prose description.
        explanation: Longer LLM-authored prose explanation of the spatial result.
        legend_placement: Legend placement, "overlay" or "side".
        base_layer_attribution: Attribution text of the base layer.
        framing: "geo" (default) or a static insets picture of region layers.
    """

    model_config = ConfigDict(populate_by_name=True)

    layers: List[MapLayer] = Field(..., description="One MapLayer per dataset.")
    data: List[dict] = Field(
        default_factory=list,
        description=(
            "Flat tabular rows; INPUT-ONLY — excluded from ``output``, " "routed to response.data by the renderer."
        ),
    )
    datasets: List[dict] = Field(
        default_factory=list,
        description=(
            "Per-layer GeoJSON/rows payloads [{dataset, layer, data_shape, payload}]; "
            "INCLUDED in output (unlike ``data``). Stripped from the FEAT-224 "
            "artifact definition to keep chat storage lean."
        ),
    )
    viewport: Optional[MapViewport] = Field(
        default=None,
        description="Viewport hints (bbox + optional center/zoom).",
    )
    query: Optional[MapQuery] = Field(
        default=None,
        description="Echoed SpatialFilterSpec parameters.",
    )
    base_layer: Optional[str] = Field(
        default=None,
        alias="baseLayer",
        description="Optional base-tile/style hint (e.g. OSM tile URL or Mapbox style id).",
    )
    legend_placement: Optional[Literal["overlay", "side"]] = Field(
        default=None, alias="legendPlacement", description="Legend as an overlay (default) or a column left of the map."
    )
    base_layer_attribution: Optional[str] = Field(
        default=None,
        alias="baseLayerAttribution",
        max_length=200,
        description="Plain-text attribution shown with baseLayer (no HTML).",
    )
    framing: Optional[Literal["geo", "us-ca-insets", "us-insets"]] = Field(
        default=None, description="geo (default) or a static insets picture of region layers (no tiles, no zoom)."
    )
    title: Optional[str] = Field(
        default=None,
        description="Short map title.",
    )
    description: Optional[str] = Field(
        default=None,
        description="Short prose description of the map.",
    )
    explanation: Optional[str] = Field(
        default=None,
        description="Longer LLM-authored prose explanation of the spatial result.",
    )

    @model_validator(mode="after")
    def _validate_column_names(self) -> "StructuredMapConfig":
        """Validate that every declared column name exists in the data rows.

        When ``data`` is non-empty, every ``layer.columns[*].name`` must appear
        as a key in ``data[0]``.  This mirrors the ``StructuredTableConfig``
        column-name check.

        MULTI-LAYER LIMITATION:
        ``data`` in this context is expected to be a *flat union* of all layer
        columns (or left empty, which is the normal renderer path).  For
        multi-layer configs where each layer has distinct property columns, the
        check against a single ``data[0]`` row is a footgun: a column present
        only in layer B will appear missing when ``data[0]`` is a row from
        layer A.

        **The renderer always passes ``data=[]``** (see ``StructuredMapRenderer``),
        which skips this validator entirely.  The validator only fires when a
        caller constructs ``StructuredMapConfig`` directly with non-empty ``data``
        rows — in that case, ``data`` MUST be a flat union of all layer columns,
        or the caller should omit ``data`` altogether.

        Returns:
            The validated ``StructuredMapConfig`` instance.

        Raises:
            ValueError: When a ``column.name`` is absent from ``data[0].keys()``
                and ``data`` is non-empty.
        """
        if self.data:
            cols = set(self.data[0].keys())
            for layer in self.layers:
                missing = [c.name for c in layer.columns if c.name not in cols]
                if missing:
                    raise ValueError(f"column names not present in data rows: {missing}")
        return self
