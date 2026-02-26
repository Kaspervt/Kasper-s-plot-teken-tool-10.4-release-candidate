# -*- coding: utf-8 -*-

# -------------------------
# Imports
# -------------------------
import json
import math
import os
import re

from PyQt5.QtCore import QVariant, QSettings, Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QWizard, QWizardPage, QVBoxLayout, QFormLayout, QLineEdit, QPushButton,
    QMessageBox, QComboBox, QGroupBox, QRadioButton, QLabel, QWidget, QCheckBox,
    QDialog, QHBoxLayout, QTableWidget, QTableWidgetItem, QDoubleSpinBox
)
from qgis.core import (
    QgsVectorLayer, QgsField, QgsFeature, QgsGeometry, QgsRectangle,
    QgsPointXY, QgsProject, QgsCoordinateReferenceSystem, QgsWkbTypes,
    QgsFeatureRequest, QgsCoordinateTransform, QgsFillSymbol, QgsRuleBasedRenderer,
    edit
)
from qgis.gui import QgsMapToolEmitPoint
from qgis.utils import iface


# -------------------------
# Parsing en validatie
# -------------------------
DEBUG = False


def debug_log(message):
    if DEBUG:
        print(message)


def parse_float_text(text, label, allow_negative=False):
    raw = (text or "").strip()
    if not raw:
        raise ValueError(f"{label} mag niet leeg zijn")

    normalized = raw.replace(" ", "").replace(",", ".")
    try:
        value = float(normalized)
    except ValueError:
        raise ValueError(f"Ongeldige waarde voor {label}: {raw}")

    if not allow_negative and value < 0:
        raise ValueError(f"Negatieve waarde is niet toegestaan voor {label}")
    return value


def sanitize_proefcode(value):
    text = (value or "").strip().replace(" ", "_")
    text = re.sub(r"[^A-Za-z0-9_-]", "", text)
    return text


def parse_int_text(text, label, min_value=None):
    raw = (text or "").strip()
    if not raw:
        raise ValueError(f"{label} mag niet leeg zijn")
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"Ongeldige waarde voor {label}: {raw}")
    if min_value is not None and value < min_value:
        raise ValueError(f"{label} moet ≥ {min_value} zijn")
    return value


def expand_pattern_tuples(pattern_tuples):
    expanded = []
    for value, count in pattern_tuples:
        expanded.extend([float(value)] * int(count))
    return expanded


def pattern_tuples_to_text(pattern_tuples):
    if not pattern_tuples:
        return "Geen patroon ingesteld"

    def format_distance(value):
        number = float(value)
        if number.is_integer():
            return str(int(number))
        return f"{number:g}".replace('.', ',')

    parts = [f"{format_distance(value)}m × {count}" for value, count in pattern_tuples]
    return "; ".join(parts)


def validate_pattern_tuples(pattern_tuples, label):
    if not pattern_tuples:
        raise ValueError(f"{label} bevat geen patroonregels")

    for idx, pair in enumerate(pattern_tuples, start=1):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"{label}: ongeldige regel op rij {idx}")
        value, count = pair
        value = float(value)
        count = int(count)
        if value < 0:
            raise ValueError(f"{label}: afstand moet ≥ 0 zijn (rij {idx})")
        if count <= 0:
            raise ValueError(f"{label}: aantal moet > 0 zijn (rij {idx})")

    if not expand_pattern_tuples(pattern_tuples):
        raise ValueError(f"{label} levert een leeg patroon op")


def create_help_widget(text, image_filename=None):
    container = QWidget()
    layout = QVBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 8)

    help_label = QLabel()
    help_label.setWordWrap(True)

    base_dir = os.path.dirname(__file__) if "__file__" in globals() else os.getcwd()
    assets_dir = os.path.join(base_dir, "assets")
    image_path = os.path.join(assets_dir, image_filename) if image_filename else None

    if image_path and os.path.exists(image_path):
        pixmap = QPixmap(image_path)
        if not pixmap.isNull():
            scaled = pixmap.scaled(520, 5200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            help_label.setPixmap(scaled)
        else:
            help_label.setText(text)
    else:
        help_label.setText(text)

    layout.addWidget(help_label)
    return container


def split_pattern_tokens(text):
    tokens = []
    current = []

    for idx, ch in enumerate(text):
        if ch == ',':
            prev_char = text[idx - 1] if idx > 0 else ''
            next_char = text[idx + 1] if idx + 1 < len(text) else ''
            current_token = ''.join(current).lower()
            is_decimal_comma = prev_char.isdigit() and next_char.isdigit() and ('x' not in current_token)

            if is_decimal_comma:
                current.append(ch)
            else:
                if current:
                    tokens.append(''.join(current).strip())
                    current = []
        elif ch.isspace() or ch == ';':
            if current:
                tokens.append(''.join(current).strip())
                current = []
        else:
            current.append(ch)

    if current:
        tokens.append(''.join(current).strip())

    return [t for t in tokens if t]


def parse_spacing_pattern(raw_text, label):
    text = (raw_text or "").strip()
    if not text:
        raise ValueError(f"{label} mag niet leeg zijn")

    text = re.sub(r"\s*([xX])\s*", r"\1", text)
    tokens = split_pattern_tokens(text)

    if not tokens:
        raise ValueError(f"{label} bevat geen geldige waarden")

    pattern = []
    for token in tokens:
        if 'x' in token.lower():
            parts = re.split(r"[xX]", token)
            if len(parts) != 2:
                raise ValueError(f"Ongeldig patroon-item '{token}' in {label}")

            value_text, count_text = parts[0].strip(), parts[1].strip()
            try:
                value = float(value_text.replace(',', '.'))
            except ValueError:
                raise ValueError(f"Ongeldige spacing-waarde '{value_text}' in {label}")

            try:
                count = int(count_text)
            except ValueError:
                raise ValueError(f"Ongeldige herhaling '{count_text}' in {label}")

            if count <= 0:
                raise ValueError(f"Herhaling moet > 0 zijn in {label}")
            if value < 0:
                raise ValueError(f"Negatieve spacing is niet toegestaan in {label}")

            pattern.extend([value] * count)
        else:
            try:
                value = float(token.replace(',', '.'))
            except ValueError:
                raise ValueError(f"Ongeldige spacing-waarde '{token}' in {label}")

            if value < 0:
                raise ValueError(f"Negatieve spacing is niet toegestaan in {label}")
            pattern.append(value)

    if not pattern:
        raise ValueError(f"{label} bevat geen geldige spacing")

    return pattern


def resolve_spacing_pattern(mode_constant, const_text, pattern_text, label):
    if mode_constant:
        return [parse_float_text(const_text, f"{label} (constant)")]
    return parse_spacing_pattern(pattern_text, f"{label} (patroon)")


def normalize_output_mode(value):
    mode = str(value or "combined")
    return mode if mode in ("combined", "separate") else "combined"


# -------------------------
# Generator
# -------------------------
def build_axis_positions(start_value, cell_size, count, spacing_pattern):
    positions = [start_value]
    current = start_value

    for step in range(1, count):
        spacing = spacing_pattern[(step - 1) % len(spacing_pattern)]
        current += cell_size + spacing
        positions.append(current)

    return positions


def rotate_point(point, center, angle_deg):
    angle_rad = math.radians(angle_deg)
    tx = point.x() - center.x()
    ty = point.y() - center.y()
    rx = tx * math.cos(angle_rad) - ty * math.sin(angle_rad)
    ry = tx * math.sin(angle_rad) + ty * math.cos(angle_rad)
    return QgsPointXY(rx + center.x(), ry + center.y())


def build_cell_order(rows, cols, start_corner, order_mode, number_style):
    row_range = list(range(rows))
    col_range = list(range(cols))

    if start_corner in ("linksboven", "rechtsboven"):
        row_range = list(reversed(row_range))
    if start_corner in ("rechtsboven", "rechtsonder"):
        col_range = list(reversed(col_range))

    row_major = order_mode == "rij"
    snake = number_style == "slingerend"

    ordered = []
    if row_major:
        for idx_i, row in enumerate(row_range):
            cols_iter = col_range
            # Slingerend bij rij-voor-rij: elke volgende rij draait om.
            if snake and idx_i % 2 == 1:
                cols_iter = list(reversed(col_range))
            for col in cols_iter:
                ordered.append((row, col))
    else:
        for idx_i, col in enumerate(col_range):
            rows_iter = row_range
            # Slingerend bij kolom-voor-kolom: elke volgende kolom draait om.
            if snake and idx_i % 2 == 1:
                rows_iter = list(reversed(row_range))
            for row in rows_iter:
                ordered.append((row, col))

    return ordered

def make_bruto_geom(x, y, cell_width, cell_length, start_point, angle):
    rect = QgsRectangle(x, y, x + cell_width, y + cell_length)
    geom = QgsGeometry.fromRect(rect)
    geom.translate(-start_point.x(), -start_point.y())
    geom.rotate(angle, QgsPointXY(0, 0))
    geom.translate(start_point.x(), start_point.y())
    return geom


def make_netto_geom(x, y, cell_width, cell_length, netto_x, netto_y, start_point, angle):
    rect = QgsRectangle(
        x + netto_x,
        y + netto_y,
        x + cell_width - netto_x,
        y + cell_length - netto_y
    )
    geom = QgsGeometry.fromRect(rect)
    geom.translate(-start_point.x(), -start_point.y())
    geom.rotate(angle, QgsPointXY(0, 0))
    geom.translate(start_point.x(), start_point.y())
    return geom


def make_proefveldblok_geom(bruto_geometries, start_point, angle, marge_x, marge_y):
    if not bruto_geometries:
        return None, None, None

    unrotated = []
    for geom in bruto_geometries:
        g = QgsGeometry(geom)
        g.translate(-start_point.x(), -start_point.y())
        g.rotate(-angle, QgsPointXY(0, 0))
        g.translate(start_point.x(), start_point.y())
        unrotated.append(g)

    bbox = unrotated[0].boundingBox()
    for g in unrotated[1:]:
        bbox.combineExtentWith(g.boundingBox())

    grid_bbox = QgsRectangle(
        bbox.xMinimum() - marge_x,
        bbox.yMinimum() - marge_y,
        bbox.xMaximum() + marge_x,
        bbox.yMaximum() + marge_y
    )

    blok = QgsGeometry.fromRect(grid_bbox)
    blok.translate(-start_point.x(), -start_point.y())
    blok.rotate(angle, QgsPointXY(0, 0))
    blok.translate(start_point.x(), start_point.y())

    kaart_bbox = blok.boundingBox()
    return blok, grid_bbox, kaart_bbox


def compute_object_xmin_grid(start_x, cell_width, cols, spacing_x_pattern, align_target, proefveld_marge_x):
    bruto_xmin = min(build_axis_positions(start_x, cell_width, cols, spacing_x_pattern))
    if align_target == "proefveldblok":
        return bruto_xmin - proefveld_marge_x
    return bruto_xmin


def auto_snap_axis_for_line(line_geom_grid):
    if not line_geom_grid or line_geom_grid.isEmpty():
        return "y"
    bbox = line_geom_grid.boundingBox()
    width = bbox.xMaximum() - bbox.xMinimum()
    height = bbox.yMaximum() - bbox.yMinimum()
    # Horizontale spuitsporen -> snap in Y (loodrecht), anders in X.
    return "y" if width >= height else "x"


def line_endpoints_from_geometry(geom):
    if not geom or geom.isEmpty():
        return None, None
    flat = QgsWkbTypes.flatType(geom.wkbType())
    if flat == QgsWkbTypes.LineString:
        line = geom.asPolyline()
        if len(line) >= 2:
            return line[0], line[-1]
    elif flat == QgsWkbTypes.MultiLineString:
        multi = geom.asMultiPolyline()
        best = []
        best_len = -1.0
        for part in multi:
            if len(part) < 2:
                continue
            l = QgsGeometry.fromPolylineXY(part).length()
            if l > best_len:
                best_len = l
                best = part
        if len(best) >= 2:
            return best[0], best[-1]
    return None, None


def project_point_to_geometry(point, geom):
    if not geom or geom.isEmpty():
        return point
    result = geom.closestSegmentWithContext(point)
    if result and len(result) >= 2:
        return result[1]
    return point


def angle_from_line_geometry(geom, anchor_point):
    pa, pb = line_endpoints_from_geometry(geom)
    if pa is None or pb is None:
        raise ValueError("Kan geen richting uit lijngeometrie bepalen")
    dx = pb.x() - pa.x()
    dy = pb.y() - pa.y()
    angle_deg = math.degrees(math.atan2(dy, dx))
    return 90 - angle_deg


def angle_for_spuitspoor_mode(geom, anchor_point):
    # Alleen voor spuitspoor-modus: kwartslag zodat spuitspoor de grid-Y-as bepaalt.
    return angle_from_line_geometry(geom, anchor_point) + 90.0


def compute_anchor_object_value(rule, snap_axis, x_positions, y_positions, cell_width, cell_length, proefveld_marge_x, proefveld_marge_y, spacing_x_pattern, spacing_y_pattern, corridor_choice):
    bruto_xmin = min(x_positions)
    bruto_xmax = max(x_positions) + cell_width
    bruto_ymin = min(y_positions)
    bruto_ymax = max(y_positions) + cell_length

    if rule in ("proefblok_left_edge", "proefblok_left_edge_on_line"):
        return (bruto_ymin - proefveld_marge_y) if snap_axis == "y" else (bruto_xmin - proefveld_marge_x)
    if rule in ("bruto_center", "bruto_center_on_line"):
        return (bruto_ymin + bruto_ymax) * 0.5 if snap_axis == "y" else (bruto_xmin + bruto_xmax) * 0.5
    if rule in ("corridor_center", "corridor_center_on_line"):
        corridors = []
        if snap_axis == "y":
            for i in range(len(y_positions) - 1):
                corridors.append(y_positions[i] + cell_length + 0.5 * spacing_y_pattern[i % len(spacing_y_pattern)])
        else:
            for i in range(len(x_positions) - 1):
                corridors.append(x_positions[i] + cell_width + 0.5 * spacing_x_pattern[i % len(spacing_x_pattern)])
        if corridors:
            if corridor_choice == "middle" or not isinstance(corridor_choice, int):
                return corridors[len(corridors)//2]
            idx = max(1, min(int(corridor_choice), len(corridors))) - 1
            return corridors[idx]
    return bruto_ymin if snap_axis == "y" else bruto_xmin


def _corner_from_bbox(start_corner, xmin, ymin, xmax, ymax):
    # Koppel start-corner uit nummering naar exacte hoekcoördinaat.
    corners = {
        "linksonder": QgsPointXY(xmin, ymin),
        "linksboven": QgsPointXY(xmin, ymax),
        "rechtsboven": QgsPointXY(xmax, ymax),
        "rechtsonder": QgsPointXY(xmax, ymin)
    }
    return corners.get(start_corner, corners["linksboven"])


def compute_corner_anchor_shift(anchor_point, ref_origin, angle, start_x, start_y,
                                cell_width, cell_length, rows, cols,
                                spacing_x_pattern, spacing_y_pattern,
                                start_corner, align_target,
                                proefveld_marge_x=0.0, proefveld_marge_y=0.0):
    # In MODE_AB_EXISTING is het klikpunt de exacte hoek van bruto/proefblok.
    anchor_grid = rotate_point(anchor_point, ref_origin, -angle)
    start_grid = rotate_point(QgsPointXY(start_x, start_y), ref_origin, -angle)

    x_positions = build_axis_positions(start_grid.x(), cell_width, cols, spacing_x_pattern)
    y_positions = build_axis_positions(start_grid.y(), cell_length, rows, spacing_y_pattern)

    xmin = min(x_positions)
    xmax = max(x_positions) + cell_width
    ymin = min(y_positions)
    ymax = max(y_positions) + cell_length

    if align_target == "proefblok":
        xmin -= proefveld_marge_x
        xmax += proefveld_marge_x
        ymin -= proefveld_marge_y
        ymax += proefveld_marge_y

    chosen_corner = _corner_from_bbox(start_corner, xmin, ymin, xmax, ymax)
    shift_dx = anchor_grid.x() - chosen_corner.x()
    shift_dy = anchor_grid.y() - chosen_corner.y()
    return shift_dx, shift_dy


def build_final_geometries(cell_length, cell_width, rows, cols, start_x, start_y, angle,
                           spacing_x_pattern, spacing_y_pattern, start_corner, order_mode, number_style,
                           make_netto=False, netto_x=0.0, netto_y=0.0,
                           make_proefveldblok=False, proefveld_marge_x=0.0, proefveld_marge_y=0.0,
                           shift_dx=0.0, shift_dy=0.0):
    start_point = QgsPointXY(start_x, start_y)
    x_positions = build_axis_positions(start_x, cell_width, cols, spacing_x_pattern)
    y_positions = build_axis_positions(start_y, cell_length, rows, spacing_y_pattern)
    order = build_cell_order(rows, cols, start_corner, order_mode, number_style)

    bruto_items = []
    netto_items = []
    bruto_geometries = []

    for cell_counter, (row, col) in enumerate(order, start=1):
        x = x_positions[col]
        y = y_positions[row]

        bruto_geom = make_bruto_geom(x, y, cell_width, cell_length, start_point, angle)
        if shift_dx != 0.0 or shift_dy != 0.0:
            bruto_geom.translate(shift_dx, shift_dy)
        bruto_geometries.append(bruto_geom)
        bruto_items.append((cell_counter, row + 1, col + 1, bruto_geom))

        if make_netto:
            netto_geom = make_netto_geom(x, y, cell_width, cell_length, netto_x, netto_y, start_point, angle)
            if shift_dx != 0.0 or shift_dy != 0.0:
                netto_geom.translate(shift_dx, shift_dy)
            netto_items.append((cell_counter, row + 1, col + 1, netto_geom))

    proefveld_geom = None
    proefveld_bbox = None
    if make_proefveldblok and bruto_geometries:
        pivot_map = QgsPointXY(start_x + shift_dx, start_y + shift_dy)
        grid_space_geoms = []
        for geom in bruto_geometries:
            g = QgsGeometry(geom)
            g.rotate(-angle, pivot_map)
            grid_space_geoms.append(g)

        union_grid = QgsGeometry.unaryUnion(grid_space_geoms)
        bbox_grid = union_grid.boundingBox()
        bbox_grid_with_margin = QgsRectangle(
            bbox_grid.xMinimum() - proefveld_marge_x,
            bbox_grid.yMinimum() - proefveld_marge_y,
            bbox_grid.xMaximum() + proefveld_marge_x,
            bbox_grid.yMaximum() + proefveld_marge_y
        )
        proefveld_geom = QgsGeometry.fromRect(bbox_grid_with_margin)
        proefveld_geom.rotate(angle, pivot_map)
        proefveld_bbox = proefveld_geom.boundingBox()

    return {
        "bruto_items": bruto_items,
        "netto_items": netto_items,
        "proefveld_geom": proefveld_geom,
        "proefveld_bbox": proefveld_bbox,
        "plots_aantal": len(bruto_items)
    }


def apply_combined_grid_style(layer):
    if layer is None:
        return
    symbol_bruto = QgsFillSymbol.createSimple({
        "color": "255,255,0,30",
        "outline_color": "140,110,0,220",
        "outline_width": "0.3"
    })
    symbol_netto = QgsFillSymbol.createSimple({
        "style": "no",
        "outline_color": "0,110,230,220",
        "outline_width": "0.35"
    })
    symbol_proefblok = QgsFillSymbol.createSimple({
        "style": "no",
        "outline_color": "220,40,40,220",
        "outline_width": "0.8"
    })

    root_rule = QgsRuleBasedRenderer.Rule(QgsFillSymbol.createSimple({"style": "no"}))

    r_proefblok = QgsRuleBasedRenderer.Rule(symbol_proefblok)
    r_proefblok.setFilterExpression("feature_type = 'proefblok'")
    r_proefblok.setLabel("Proefblok")
    root_rule.appendChild(r_proefblok)

    r_bruto = QgsRuleBasedRenderer.Rule(symbol_bruto)
    r_bruto.setFilterExpression("feature_type = 'bruto'")
    r_bruto.setLabel("Bruto")
    root_rule.appendChild(r_bruto)

    r_netto = QgsRuleBasedRenderer.Rule(symbol_netto)
    r_netto.setFilterExpression("feature_type = 'netto'")
    r_netto.setLabel("Netto")
    root_rule.appendChild(r_netto)

    renderer = QgsRuleBasedRenderer(root_rule)
    layer.setRenderer(renderer)


def apply_preview_style(layer, kind):
    if layer is None:
        return
    if kind == "proefblok":
        symbol = QgsFillSymbol.createSimple({
            "style": "no",
            "outline_color": "220,40,40,220",
            "outline_width": "0.9"
        })
    elif kind == "bruto":
        symbol = QgsFillSymbol.createSimple({
            "color": "255,255,0,20",
            "outline_color": "140,110,0,220",
            "outline_width": "0.25"
        })
    else:
        symbol = QgsFillSymbol.createSimple({
            "style": "no",
            "outline_color": "0,110,230,220",
            "outline_width": "0.3"
        })
    layer.renderer().setSymbol(symbol)


def create_combined_layer(crs, proefcode, proefcode_sanitized, payload,
                          make_netto=False, netto_x=0.0, netto_y=0.0,
                          make_proefveldblok=False, proefveld_marge_x=0.0, proefveld_marge_y=0.0):
    grid_layer = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_grid_all", "memory")
    provider = grid_layer.dataProvider()
    provider.addAttributes([
        QgsField("proef", QVariant.String),
        QgsField("feature_type", QVariant.String),
        QgsField("id", QVariant.Int),
        QgsField("row", QVariant.Int),
        QgsField("col", QVariant.Int),
        QgsField("netto_x", QVariant.Double),
        QgsField("netto_y", QVariant.Double),
        QgsField("netto_area", QVariant.Double),
        QgsField("marge_x", QVariant.Double),
        QgsField("marge_y", QVariant.Double),
        QgsField("plots_aantal", QVariant.Int),
        QgsField("area_m2", QVariant.Double)
    ])
    grid_layer.updateFields()

    features = []
    for cell_id, row, col, geom in payload["bruto_items"]:
        feat = QgsFeature(grid_layer.fields())
        feat.setGeometry(geom)
        feat.setAttributes([proefcode, "bruto", cell_id, row, col, None, None, None, None, None, None, float(geom.area())])
        features.append(feat)

    if make_netto:
        for cell_id, row, col, geom in payload["netto_items"]:
            feat = QgsFeature(grid_layer.fields())
            feat.setGeometry(geom)
            feat.setAttributes([proefcode, "netto", cell_id, row, col, float(netto_x), float(netto_y), float(geom.area()), None, None, None, float(geom.area())])
            features.append(feat)

    if make_proefveldblok and payload["proefveld_geom"] is not None:
        geom = payload["proefveld_geom"]
        feat = QgsFeature(grid_layer.fields())
        feat.setGeometry(geom)
        feat.setAttributes([proefcode, "proefblok", 1, None, None, None, None, None, float(proefveld_marge_x), float(proefveld_marge_y), payload["plots_aantal"], float(geom.area())])
        features.append(feat)

    provider.addFeatures(features)
    grid_layer.updateExtents()
    apply_combined_grid_style(grid_layer)
    QgsProject.instance().addMapLayer(grid_layer)

    layers = {"combined": grid_layer}
    return {
        "layers": layers,
        "bruto_layer": grid_layer,
        "netto_layer": grid_layer,
        "proefveld_layer": grid_layer,
        "plots_aantal": payload["plots_aantal"],
        "proefveld_grid_bbox": payload["proefveld_bbox"],
        "proefveld_kaart_bbox": payload["proefveld_bbox"]
    }


def create_separate_layers(crs, proefcode, proefcode_sanitized, payload,
                           make_netto=False, netto_x=0.0, netto_y=0.0,
                           make_proefveldblok=False, proefveld_marge_x=0.0, proefveld_marge_y=0.0):
    bruto_layer = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_plots_bruto", "memory")
    bruto_provider = bruto_layer.dataProvider()
    bruto_provider.addAttributes([
        QgsField("proef", QVariant.String), QgsField("id", QVariant.Int),
        QgsField("row", QVariant.Int), QgsField("col", QVariant.Int),
        QgsField("area_m2", QVariant.Double)
    ])
    bruto_layer.updateFields()
    bruto_feats = []
    for cell_id, row, col, geom in payload["bruto_items"]:
        f = QgsFeature(bruto_layer.fields())
        f.setGeometry(geom)
        f.setAttributes([proefcode, cell_id, row, col, float(geom.area())])
        bruto_feats.append(f)
    bruto_provider.addFeatures(bruto_feats)
    bruto_layer.updateExtents()
    apply_preview_style(bruto_layer, "bruto")
    QgsProject.instance().addMapLayer(bruto_layer)

    netto_layer = None
    if make_netto:
        netto_layer = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_plots_netto", "memory")
        netto_provider = netto_layer.dataProvider()
        netto_provider.addAttributes([
            QgsField("proef", QVariant.String), QgsField("id", QVariant.Int),
            QgsField("row", QVariant.Int), QgsField("col", QVariant.Int),
            QgsField("netto_x", QVariant.Double), QgsField("netto_y", QVariant.Double),
            QgsField("area_m2", QVariant.Double)
        ])
        netto_layer.updateFields()
        netto_feats = []
        for cell_id, row, col, geom in payload["netto_items"]:
            f = QgsFeature(netto_layer.fields())
            f.setGeometry(geom)
            f.setAttributes([proefcode, cell_id, row, col, float(netto_x), float(netto_y), float(geom.area())])
            netto_feats.append(f)
        netto_provider.addFeatures(netto_feats)
        netto_layer.updateExtents()
        apply_preview_style(netto_layer, "netto")
        QgsProject.instance().addMapLayer(netto_layer)

    proefveld_layer = None
    if make_proefveldblok and payload["proefveld_geom"] is not None:
        proefveld_layer = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_proefblok", "memory")
        proef_provider = proefveld_layer.dataProvider()
        proef_provider.addAttributes([
            QgsField("proef", QVariant.String), QgsField("id", QVariant.Int),
            QgsField("marge_x", QVariant.Double), QgsField("marge_y", QVariant.Double),
            QgsField("plots_aantal", QVariant.Int), QgsField("area_m2", QVariant.Double)
        ])
        proefveld_layer.updateFields()
        f = QgsFeature(proefveld_layer.fields())
        f.setGeometry(payload["proefveld_geom"])
        f.setAttributes([proefcode, 1, float(proefveld_marge_x), float(proefveld_marge_y), payload["plots_aantal"], float(payload["proefveld_geom"].area())])
        proef_provider.addFeature(f)
        proefveld_layer.updateExtents()
        apply_preview_style(proefveld_layer, "proefblok")
        QgsProject.instance().addMapLayer(proefveld_layer)

    layers = {"bruto": bruto_layer, "netto": netto_layer, "proefblok": proefveld_layer}
    return {
        "layers": layers,
        "bruto_layer": bruto_layer,
        "netto_layer": netto_layer,
        "proefveld_layer": proefveld_layer,
        "plots_aantal": payload["plots_aantal"],
        "proefveld_grid_bbox": payload["proefveld_bbox"],
        "proefveld_kaart_bbox": payload["proefveld_bbox"]
    }


def create_grid_layer(crs, proefcode, proefcode_sanitized, cell_length, cell_width, rows, cols, start_x, start_y, angle,
                      spacing_x_pattern, spacing_y_pattern, start_corner, order_mode, number_style,
                      make_netto=False, netto_x=0.0, netto_y=0.0,
                      make_proefveldblok=False, proefveld_marge_x=0.0, proefveld_marge_y=0.0,
                      shift_dx=0.0, shift_dy=0.0, output_mode="combined"):
    payload = build_final_geometries(
        cell_length, cell_width, rows, cols, start_x, start_y, angle,
        spacing_x_pattern, spacing_y_pattern, start_corner, order_mode, number_style,
        make_netto, netto_x, netto_y, make_proefveldblok, proefveld_marge_x, proefveld_marge_y,
        shift_dx, shift_dy
    )

    output_mode = normalize_output_mode(output_mode)
    if output_mode == "separate":
        return create_separate_layers(
            crs, proefcode, proefcode_sanitized, payload,
            make_netto, netto_x, netto_y, make_proefveldblok, proefveld_marge_x, proefveld_marge_y
        )

    return create_combined_layer(
        crs, proefcode, proefcode_sanitized, payload,
        make_netto, netto_x, netto_y, make_proefveldblok, proefveld_marge_x, proefveld_marge_y
    )



# Dialoog om spacing-patronen als tabel te bewerken.
class SpacingPatternDialog(QDialog):
    def __init__(self, title, initial_tuples=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 340)

        root = QVBoxLayout(self)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Afstand (m)", "Aantal"])
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table)

        row_buttons = QHBoxLayout()
        self.add_row_button = QPushButton("+ Rij toevoegen")
        self.remove_row_button = QPushButton("- Rij verwijderen")
        row_buttons.addWidget(self.add_row_button)
        row_buttons.addWidget(self.remove_row_button)
        row_buttons.addStretch()
        root.addLayout(row_buttons)

        action_buttons = QHBoxLayout()
        action_buttons.addStretch()
        self.ok_button = QPushButton("OK")
        self.cancel_button = QPushButton("Annuleer")
        action_buttons.addWidget(self.ok_button)
        action_buttons.addWidget(self.cancel_button)
        root.addLayout(action_buttons)

        self.add_row_button.clicked.connect(self.add_empty_row)
        self.remove_row_button.clicked.connect(self.remove_selected_row)
        self.ok_button.clicked.connect(self._validate_and_accept)
        self.cancel_button.clicked.connect(self.reject)

        initial = initial_tuples or []
        if initial:
            for value, count in initial:
                self._append_row(value, count)
        else:
            self._append_row(0.0, 1)

        self.pattern_tuples = []
        self.expanded_pattern = []

    def _append_row(self, value, count):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(str(value)))
        self.table.setItem(row, 1, QTableWidgetItem(str(count)))

    def add_empty_row(self):
        self._append_row(0.0, 1)

    def remove_selected_row(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def _read_tuples_from_table(self):
        tuples = []
        if self.table.rowCount() == 0:
            raise ValueError("Voeg minimaal 1 patroonregel toe")

        for row in range(self.table.rowCount()):
            distance_item = self.table.item(row, 0)
            count_item = self.table.item(row, 1)
            distance_text = distance_item.text() if distance_item else ""
            count_text = count_item.text() if count_item else ""

            distance = parse_float_text(distance_text, f"Afstand (rij {row + 1})")
            if distance < 0:
                raise ValueError(f"Afstand moet ≥ 0 zijn (rij {row + 1})")

            try:
                count = int(count_text.strip())
            except Exception:
                raise ValueError(f"Aantal moet een geheel getal zijn (rij {row + 1})")
            if count <= 0:
                raise ValueError(f"Aantal moet > 0 zijn (rij {row + 1})")

            tuples.append((distance, count))

        return tuples

    def _validate_and_accept(self):
        try:
            tuples = self._read_tuples_from_table()
            validate_pattern_tuples(tuples, "Patroon")
            self.pattern_tuples = tuples
            self.expanded_pattern = expand_pattern_tuples(tuples)
            self.accept()
        except Exception as e:
            QMessageBox.warning(self, "Invoerfout", str(e))



# -------------------------
# Wizard pagina's
# -------------------------
class BasisPagina(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Basisinstellingen")

        layout = QFormLayout()
        self.proefcode_input = QLineEdit()
        self.spacing_enabled_checkbox = QCheckBox("Tussenruimte instellen")
        self.spacing_enabled_checkbox.setChecked(True)
        self.make_netto_checkbox = QCheckBox("Maak netto plots")
        self.make_netto_checkbox.setChecked(True)
        self.make_proefveld_checkbox = QCheckBox("Maak proefblok")
        self.make_proefveld_checkbox.setChecked(True)

        self.output_mode_combo = QComboBox()
        self.output_mode_combo.addItem("Eén gecombineerde laag", "combined")
        self.output_mode_combo.addItem("Drie losse lagen", "separate")

        self.crs_combo = QComboBox()
        self.crs_combo.addItem("EPSG:28992 (Dutch RD)", "EPSG:28992")
        self.crs_combo.addItem("EPSG:4326 (WGS84)", "EPSG:4326")
        self.crs_combo.addItem("Project-CRS", "project")

        self.cell_length_input = QLineEdit("9")
        self.cell_width_input = QLineEdit("3")
        self.num_rows_input = QLineEdit("10")
        self.num_columns_input = QLineEdit("4")

        layout.addRow("Proefnummer / Proefcode", self.proefcode_input)
        layout.addRow("", self.spacing_enabled_checkbox)
        layout.addRow("", self.make_netto_checkbox)
        layout.addRow("", self.make_proefveld_checkbox)
        layout.addRow("Output-modus", self.output_mode_combo)
        layout.addRow("Coördinatensysteem", self.crs_combo)
        layout.addRow("Plotlengte (m)", self.cell_length_input)
        layout.addRow("Plotbreedte (m)", self.cell_width_input)
        layout.addRow("Aantal rijen", self.num_rows_input)
        layout.addRow("Aantal kolommen", self.num_columns_input)

        help_widget = create_help_widget(
            "Hier stel je de bruto plotafmetingen en het aantal rijen en kolommen in.\n"
            "Bruto = plotmaat zoals ingevoerd. Tussenruimte (optioneel) wordt tussen plots toegepast.\n"
            "Later kun je netto plots laten genereren binnen deze bruto plots.",
            "basis.png"
        )

        page_layout = QVBoxLayout()
        page_layout.addWidget(help_widget)
        page_layout.addLayout(layout)
        self.setLayout(page_layout)

    def validatePage(self):
        try:
            if not self.proefcode_input.text().strip():
                raise ValueError("Proefnummer / Proefcode mag niet leeg zijn")
            if not sanitize_proefcode(self.proefcode_input.text()):
                raise ValueError("Proefnummer / Proefcode bevat geen geldige tekens")

            if parse_float_text(self.cell_length_input.text(), "Plotlengte (m)") <= 0:
                raise ValueError("Plotlengte moet groter zijn dan 0")
            if parse_float_text(self.cell_width_input.text(), "Plotbreedte (m)") <= 0:
                raise ValueError("Plotbreedte moet groter zijn dan 0")

            rows = int(self.num_rows_input.text())
            cols = int(self.num_columns_input.text())
            if rows <= 0 or cols <= 0:
                raise ValueError("Aantal rijen en kolommen moet groter zijn dan 0")
            return True
        except Exception as e:
            QMessageBox.warning(self, "Invoerfout", str(e))
            return False


class TussenruimtePagina(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Tussenruimte")

        # Intern bewaren we patroondata als tuples (afstand, aantal).
        self.pattern_x_tuples = []
        self.pattern_y_tuples = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout()

        help_widget = create_help_widget(
            "Tussenruimte is de afstand tussen plots.\n"
            "Kolomtussenruimte = afstand in X-richting.\n"
            "Rijtussenruimte = afstand in Y-richting.\n"
            "Je kunt een vaste waarde of een patroon gebruiken.",
            "tussenruimte.png"
        )
        root.addWidget(help_widget)

        mode_box = QGroupBox("Kies type tussenruimte")
        mode_layout = QVBoxLayout()
        self.mode_constant = QRadioButton("Constante tussenruimte")
        self.mode_pattern = QRadioButton("Tussenruimte als patroon")
        self.mode_constant.setChecked(True)
        mode_layout.addWidget(self.mode_constant)
        mode_layout.addWidget(self.mode_pattern)
        mode_box.setLayout(mode_layout)

        self.constant_container = QWidget()
        const_form = QFormLayout(self.constant_container)
        self.spacing_x_input = QLineEdit("0.25")
        self.spacing_y_input = QLineEdit("3")
        self.spacing_x_input.setPlaceholderText("Bijv. 0.25 of 0,25")
        self.spacing_y_input.setPlaceholderText("Bijv. 3 of 3,0")
        const_form.addRow("Tussenruimte tussen kolommen (m)", self.spacing_x_input)
        const_form.addRow("Tussenruimte tussen rijen (m)", self.spacing_y_input)

        self.pattern_container = QWidget()
        pattern_form = QFormLayout(self.pattern_container)

        self.edit_pattern_x_button = QPushButton("Patroon kolomtussenruimte bewerken…")
        self.pattern_x_summary_label = QLabel("Geen patroon ingesteld")
        self.pattern_x_summary_label.setWordWrap(True)

        self.edit_pattern_y_button = QPushButton("Patroon rijtussenruimte bewerken…")
        self.pattern_y_summary_label = QLabel("Geen patroon ingesteld")
        self.pattern_y_summary_label.setWordWrap(True)

        pattern_form.addRow(self.edit_pattern_x_button)
        pattern_form.addRow("Samenvatting kolomtussenruimte", self.pattern_x_summary_label)
        pattern_form.addRow(self.edit_pattern_y_button)
        pattern_form.addRow("Samenvatting rijtussenruimte", self.pattern_y_summary_label)

        root.addWidget(mode_box)
        root.addWidget(self.constant_container)
        root.addWidget(self.pattern_container)
        self.setLayout(root)

        self.mode_constant.toggled.connect(self._update_mode_ui)
        self.mode_pattern.toggled.connect(self._update_mode_ui)
        self.edit_pattern_x_button.clicked.connect(self._edit_pattern_x)
        self.edit_pattern_y_button.clicked.connect(self._edit_pattern_y)

        # Standaard patroon indien niets geladen is.
        self._set_pattern_x_tuples([(0.0, 1)])
        self._set_pattern_y_tuples([(0.0, 1)])
        self._update_mode_ui()

    def _set_pattern_x_tuples(self, tuples):
        self.pattern_x_tuples = [(float(v), int(n)) for v, n in tuples]
        self.pattern_x_summary_label.setText(pattern_tuples_to_text(self.pattern_x_tuples))

    def _set_pattern_y_tuples(self, tuples):
        self.pattern_y_tuples = [(float(v), int(n)) for v, n in tuples]
        self.pattern_y_summary_label.setText(pattern_tuples_to_text(self.pattern_y_tuples))

    def _edit_pattern_x(self):
        dialog = SpacingPatternDialog(
            "Patroon kolomtussenruimte",
            initial_tuples=self.pattern_x_tuples,
            parent=self
        )
        if dialog.exec_() == QDialog.Accepted:
            self._set_pattern_x_tuples(dialog.pattern_tuples)

    def _edit_pattern_y(self):
        dialog = SpacingPatternDialog(
            "Patroon rijtussenruimte",
            initial_tuples=self.pattern_y_tuples,
            parent=self
        )
        if dialog.exec_() == QDialog.Accepted:
            self._set_pattern_y_tuples(dialog.pattern_tuples)

    def _update_mode_ui(self):
        use_constant = self.mode_constant.isChecked()
        self.constant_container.setVisible(use_constant)
        self.constant_container.setEnabled(use_constant)
        self.pattern_container.setVisible(not use_constant)
        self.pattern_container.setEnabled(not use_constant)

    def validatePage(self):
        try:
            if self.mode_constant.isChecked():
                parse_float_text(self.spacing_x_input.text(), "Tussenruimte tussen kolommen (m)")
                parse_float_text(self.spacing_y_input.text(), "Tussenruimte tussen rijen (m)")
            else:
                validate_pattern_tuples(self.pattern_x_tuples, "Patroon kolomtussenruimte")
                validate_pattern_tuples(self.pattern_y_tuples, "Patroon rijtussenruimte")
            return True
        except Exception as e:
            QMessageBox.warning(self, "Invoerfout", str(e))
            return False


class OrientatiePagina(QWizardPage):
    MODE_SPUITSPOOR = "spuitspoor"
    MODE_AB_CLICK = "ab_click"
    MODE_AB_EXISTING = "ab_existing"

    def __init__(self, wizard_ref):
        super().__init__()
        self.wizard_ref = wizard_ref
        self.selected_line_layer = None
        self.selected_line_feature_id = None
        self.ab_point_a = None
        self.ab_point_b = None
        self.anchor_point = None
        self.spuitspoor_layer = None
        self.spuitspoor_feature_id = None
        self.spuitspoor_geom_work = None
        self.slide_along_line_m = 0.0
        self.align_target_mode3 = "bruto"
        self.setTitle("Plaatsingsmodus")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout()

        mode_box = QGroupBox("Kies plaatsingsmodus")
        mode_layout = QVBoxLayout()
        self.mode_spuitspoor = QRadioButton("1) Spuitspoor-gebaseerd")
        self.mode_ab_click = QRadioButton("2) Nieuwe AB-lijn (A/B klikken)")
        self.mode_ab_existing = QRadioButton("3) Richting uit bestaande lijn")
        self.mode_ab_click.setChecked(True)
        mode_layout.addWidget(self.mode_spuitspoor)
        mode_layout.addWidget(self.mode_ab_click)
        mode_layout.addWidget(self.mode_ab_existing)
        mode_box.setLayout(mode_layout)

        self.mode1_container = QWidget()
        f1 = QFormLayout(self.mode1_container)
        self.spuitspoor_layer_combo = QComboBox()
        self.select_spuitspoor_button = QPushButton("Selecteer spuitspoor in kaart")
        self.spuitspoor_label = QLabel("Nog geen spuitspoor geselecteerd")
        self.select_spuit_anchor_button = QPushButton("Klik uitlijnpunt op kaart")
        self.spuit_anchor_label = QLabel("Nog geen uitlijnpunt gekozen")
        self.anchor_rule_combo = QComboBox()
        self.anchor_rule_combo.addItem("Bruto rand op spuitspoor (plot links)", "bruto_left_edge_on_line")
        self.anchor_rule_combo.addItem("Proefblok rand op spuitspoor (plot links)", "proefblok_left_edge_on_line")
        self.anchor_rule_combo.addItem("Midden van tussenpad op spuitspoor", "corridor_center_on_line")
        self.anchor_rule_combo.addItem("Midden van plot op spuitspoor", "bruto_center_on_line")
        self.corridor_combo = QComboBox()
        self.corridor_combo.addItem("middelste", "middle")
        self.corridor_label = QLabel("Tussenpad nummer")
        self.spuit_rule_help_label = QLabel(
            "Toelichting:\n"
            "• Bruto rand = rand van de individuele plot (incl. bruto).\n"
            "• Proefblok rand = rand van het totale blok.\n"
            "• Midden van tussenpad = centreert de gekozen tussenruimte op het spuitspoor.\n"
            "• Midden van plot = centreert de plot op het spuitspoor."
        )
        self.spuit_rule_help_label.setWordWrap(True)
        self.slide_spin = QDoubleSpinBox()
        self.slide_spin.setDecimals(2)
        self.slide_spin.setRange(-5000.0, 5000.0)
        self.slide_spin.setSingleStep(0.05)
        self.slide_spin.setValue(0.0)
        self.slide_spin.setSuffix(" m")

        f1.addRow("Spuitspoor-lijnlaag", self.spuitspoor_layer_combo)
        f1.addRow(self.select_spuitspoor_button)
        f1.addRow("Gekozen spuitspoor", self.spuitspoor_label)
        f1.addRow(self.select_spuit_anchor_button)
        f1.addRow("Uitlijnpunt", self.spuit_anchor_label)
        f1.addRow("Uitlijnregel", self.anchor_rule_combo)
        f1.addRow("", self.spuit_rule_help_label)
        f1.addRow(self.corridor_label, self.corridor_combo)
        f1.addRow("Slide langs lijn", self.slide_spin)

        self.mode2_container = QWidget()
        f2 = QFormLayout(self.mode2_container)
        self.select_points_button = QPushButton("Stap 1: Kies startpunt en richting (A/B)")
        self.mode2_anchor_label = QLabel("Klik 1 = startpunt, Klik 2 = richting")
        f2.addRow(self.select_points_button)
        f2.addRow("Status", self.mode2_anchor_label)

        self.mode3_container = QWidget()
        f3 = QFormLayout(self.mode3_container)
        self.line_layer_combo = QComboBox()
        self.select_line_button = QPushButton("Stap 1: Selecteer AB-richtingslijn in kaart")
        self.selected_line_label = QLabel("Nog geen AB-lijn geselecteerd")
        self.select_anchor_button = QPushButton("Stap 2: Klik plaatsingspunt (hoek) op kaart")
        self.anchor_label = QLabel("Nog geen plaatsingspunt (hoek) gekozen")
        self.align_bruto_radio = QRadioButton("Bruto")
        self.align_proefveld_radio = QRadioButton("Proefblok")
        self.align_bruto_radio.setChecked(True)
        align_widget = QWidget()
        align_layout = QVBoxLayout(align_widget)
        align_layout.setContentsMargins(0, 0, 0, 0)
        align_layout.addWidget(self.align_bruto_radio)
        align_layout.addWidget(self.align_proefveld_radio)
        f3.addRow("AB-lijnlaag", self.line_layer_combo)
        f3.addRow(self.select_line_button)
        f3.addRow("Referentie (AB-lijn)", self.selected_line_label)
        f3.addRow(self.select_anchor_button)
        f3.addRow("Plaatsingspunt (hoek)", self.anchor_label)
        f3.addRow("Welke hoek zet je op het punt", align_widget)
        f3.addRow("Toelichting", QLabel("Klik 1 = startpunt, Klik 2 = richting van de AB-lijn."))

        fields = QWidget()
        ff = QFormLayout(fields)
        self.ax_input = QLineEdit()
        self.ay_input = QLineEdit()
        self.angle_input = QLineEdit("0")
        ff.addRow("A-punt X", self.ax_input)
        ff.addRow("A-punt Y", self.ay_input)
        ff.addRow("Rotatiehoek (graden)", self.angle_input)

        root.addWidget(mode_box)
        root.addWidget(self.mode1_container)
        root.addWidget(self.mode2_container)
        root.addWidget(self.mode3_container)
        root.addWidget(fields)
        self.setLayout(root)

        self.mode_spuitspoor.toggled.connect(self._update_mode_ui)
        self.mode_ab_click.toggled.connect(self._update_mode_ui)
        self.mode_ab_existing.toggled.connect(self._update_mode_ui)
        self.anchor_rule_combo.currentIndexChanged.connect(self._on_rule_changed)
        self.corridor_combo.currentIndexChanged.connect(lambda *_: self._trigger_preview())
        self.slide_spin.valueChanged.connect(self._on_slide_changed)
        self.align_bruto_radio.toggled.connect(self._on_mode3_align_changed)
        self.align_proefveld_radio.toggled.connect(self._on_mode3_align_changed)

        self.select_points_button.clicked.connect(self.select_two_points)
        self.select_line_button.clicked.connect(self.select_line_on_map)
        self.select_anchor_button.clicked.connect(self.select_anchor_on_map)
        self.select_spuitspoor_button.clicked.connect(self.select_spuitspoor_on_map)
        self.select_spuit_anchor_button.clicked.connect(self.select_anchor_on_map)
        self.line_layer_combo.currentIndexChanged.connect(self._on_line_layer_changed)
        self.spuitspoor_layer_combo.currentIndexChanged.connect(self._on_spuitspoor_layer_changed)

        self._update_mode_ui()

    def initializePage(self):
        self._refresh_line_layers()
        self._refresh_spuit_layers()
        self._refresh_corridor_choices()
        self._update_mode_ui()
        self._trigger_preview()

    def get_placement_mode(self):
        if self.mode_spuitspoor.isChecked():
            return self.MODE_SPUITSPOOR
        if self.mode_ab_existing.isChecked():
            return self.MODE_AB_EXISTING
        return self.MODE_AB_CLICK

    def _trigger_preview(self):
        self.wizard_ref.update_preview_layer()

    def _on_rule_changed(self):
        corridor_needed = self.anchor_rule_combo.currentData() == "corridor_center_on_line"
        mode_spuitspoor = self.get_placement_mode() == self.MODE_SPUITSPOOR
        show_corridor = corridor_needed and mode_spuitspoor
        self.corridor_label.setVisible(show_corridor)
        self.corridor_combo.setVisible(show_corridor)
        self.corridor_combo.setEnabled(show_corridor)
        self._trigger_preview()

    def _on_slide_changed(self, value):
        self.slide_along_line_m = float(value)
        self._trigger_preview()

    def _on_mode3_align_changed(self):
        self.align_target_mode3 = "proefblok" if self.align_proefveld_radio.isChecked() else "bruto"
        self._trigger_preview()

    def _update_mode_ui(self):
        mode = self.get_placement_mode()
        self.mode1_container.setVisible(mode == self.MODE_SPUITSPOOR)
        self.mode2_container.setVisible(mode == self.MODE_AB_CLICK)
        self.mode3_container.setVisible(mode == self.MODE_AB_EXISTING)
        self._on_rule_changed()

    def _refresh_line_layers(self):
        prev_layer_id = self.line_layer_combo.currentData()
        self.line_layer_combo.blockSignals(True)
        self.line_layer_combo.clear()
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsVectorLayer) and QgsWkbTypes.geometryType(layer.wkbType()) == QgsWkbTypes.LineGeometry:
                self.line_layer_combo.addItem(layer.name(), layer.id())
        if self.line_layer_combo.count() > 0:
            idx = self.line_layer_combo.findData(prev_layer_id)
            self.line_layer_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.line_layer_combo.blockSignals(False)
        self._on_line_layer_changed()

    def _refresh_spuit_layers(self):
        prev_layer_id = self.spuitspoor_layer_combo.currentData()
        self.spuitspoor_layer_combo.blockSignals(True)
        self.spuitspoor_layer_combo.clear()
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsVectorLayer) and QgsWkbTypes.geometryType(layer.wkbType()) == QgsWkbTypes.LineGeometry:
                self.spuitspoor_layer_combo.addItem(layer.name(), layer.id())
        if self.spuitspoor_layer_combo.count() > 0:
            idx = self.spuitspoor_layer_combo.findData(prev_layer_id)
            self.spuitspoor_layer_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.spuitspoor_layer_combo.blockSignals(False)
        self._on_spuitspoor_layer_changed()

    def _refresh_corridor_choices(self):
        self.corridor_combo.blockSignals(True)
        self.corridor_combo.clear()
        self.corridor_combo.addItem("middelste", "middle")
        try:
            rows = int(self.wizard_ref.page_basis.num_rows_input.text())
            for i in range(1, rows):
                self.corridor_combo.addItem(f"tussenpad {i}", i)
        except Exception:
            pass
        self.corridor_combo.blockSignals(False)

    def _on_line_layer_changed(self):
        layer_id = self.line_layer_combo.currentData()
        self.selected_line_layer = QgsProject.instance().mapLayer(layer_id) if layer_id else None
        self.selected_line_feature_id = None
        self.selected_line_label.setText("Nog geen AB-lijn geselecteerd")

    def _on_spuitspoor_layer_changed(self):
        layer_id = self.spuitspoor_layer_combo.currentData()
        self.spuitspoor_layer = QgsProject.instance().mapLayer(layer_id) if layer_id else None
        self.spuitspoor_feature_id = None
        self.spuitspoor_geom_work = None
        self.spuitspoor_label.setText("Nog geen spuitspoor geselecteerd")
        self._trigger_preview()

    def select_two_points(self):
        self.wizard_ref.point_clicks = []
        self.wizard_ref._disconnect_maptool_signal()
        self.wizard_ref.map_tool = QgsMapToolEmitPoint(iface.mapCanvas())
        self.wizard_ref.map_tool.canvasClicked.connect(self.on_two_point_click)
        iface.mapCanvas().setMapTool(self.wizard_ref.map_tool)

    def on_two_point_click(self, point, button):
        self.wizard_ref.point_clicks.append(point)
        if len(self.wizard_ref.point_clicks) != 2:
            return
        project_crs = iface.mapCanvas().mapSettings().destinationCrs()
        work_crs = self.wizard_ref.get_work_crs()
        p1_work = self._transform_point(self.wizard_ref.point_clicks[0], project_crs, work_crs)
        p2_work = self._transform_point(self.wizard_ref.point_clicks[1], project_crs, work_crs)
        if p1_work is None or p2_work is None:
            return
        self.ab_point_a, self.ab_point_b = p1_work, p2_work
        self.anchor_point = p1_work
        self.mode2_anchor_label.setText(f"Uitlijnpunt = A: X={p1_work.x():.3f}, Y={p1_work.y():.3f}")
        self._apply_ab_points(p1_work, p2_work)
        self.wizard_ref._unset_maptool()
        self._trigger_preview()

    def select_line_on_map(self):
        if not self.selected_line_layer:
            return
        self.wizard_ref._disconnect_maptool_signal()
        self.wizard_ref.map_tool = QgsMapToolEmitPoint(iface.mapCanvas())
        self.wizard_ref.map_tool.canvasClicked.connect(self.on_line_click)
        iface.mapCanvas().setMapTool(self.wizard_ref.map_tool)

    def on_line_click(self, point, button):
        feature = self._identify_line_feature(self.selected_line_layer, point)
        if not feature:
            return
        work_geom = self._transform_geom_to_work(feature.geometry(), self.selected_line_layer.crs())
        pa, pb = line_endpoints_from_geometry(work_geom)
        if not pa or not pb:
            return
        self.selected_line_feature_id = feature.id()
        self.ab_point_a, self.ab_point_b = pa, pb
        self._apply_ab_points(pa, pb)
        self.selected_line_label.setText(f"AB-lijn feature {feature.id()}")
        self.wizard_ref._unset_maptool()
        self._trigger_preview()

    def select_spuitspoor_on_map(self):
        if not self.spuitspoor_layer:
            return
        self.wizard_ref._disconnect_maptool_signal()
        self.wizard_ref.map_tool = QgsMapToolEmitPoint(iface.mapCanvas())
        self.wizard_ref.map_tool.canvasClicked.connect(self.on_spuitspoor_click)
        iface.mapCanvas().setMapTool(self.wizard_ref.map_tool)

    def on_spuitspoor_click(self, point, button):
        feature = self._identify_line_feature(self.spuitspoor_layer, point)
        if not feature:
            return
        self.spuitspoor_feature_id = feature.id()
        self.spuitspoor_geom_work = self._transform_geom_to_work(feature.geometry(), self.spuitspoor_layer.crs())
        self.spuitspoor_label.setText(f"Spuitspoor feature {feature.id()}")
        self.wizard_ref._unset_maptool()
        self._trigger_preview()

    def select_anchor_on_map(self):
        self.wizard_ref._disconnect_maptool_signal()
        self.wizard_ref.map_tool = QgsMapToolEmitPoint(iface.mapCanvas())
        self.wizard_ref.map_tool.canvasClicked.connect(self.on_anchor_click)
        iface.mapCanvas().setMapTool(self.wizard_ref.map_tool)

    def on_anchor_click(self, point, button):
        project_crs = iface.mapCanvas().mapSettings().destinationCrs()
        work_crs = self.wizard_ref.get_work_crs()
        click_work = self._transform_point(point, project_crs, work_crs)
        if click_work is None:
            return
        mode = self.get_placement_mode()
        if mode == self.MODE_SPUITSPOOR and self.spuitspoor_geom_work is not None:
            projected = project_point_to_geometry(click_work, self.spuitspoor_geom_work)
            self.anchor_point = projected
            self.spuit_anchor_label.setText(f"Uitlijnpunt: X={projected.x():.3f}, Y={projected.y():.3f}")
        elif mode == self.MODE_AB_EXISTING:
            # In mode 3 is dit het exacte hoekpunt; niet projecteren op de lijn.
            self.anchor_point = click_work
            self.anchor_label.setText(f"Plaatsingspunt (hoek): X={click_work.x():.3f}, Y={click_work.y():.3f}")
        self.wizard_ref._unset_maptool()
        self._trigger_preview()

    def _transform_point(self, point, from_crs, to_crs):
        point_xy = QgsPointXY(point.x(), point.y())
        if from_crs == to_crs:
            return point_xy
        try:
            ct = QgsCoordinateTransform(from_crs, to_crs, QgsProject.instance())
            return ct.transform(point_xy)
        except Exception:
            return None

    def _transform_geom_to_work(self, geom, layer_crs):
        work_crs = self.wizard_ref.get_work_crs()
        g = QgsGeometry(geom)
        if layer_crs != work_crs:
            ct = QgsCoordinateTransform(layer_crs, work_crs, QgsProject.instance())
            g.transform(ct)
        return g

    def _project_point_on_line(self, point, line_a, line_b):
        dx = line_b.x() - line_a.x()
        dy = line_b.y() - line_a.y()
        length_sq = dx * dx + dy * dy
        if length_sq == 0:
            return QgsPointXY(line_a.x(), line_a.y())
        t = ((point.x() - line_a.x()) * dx + (point.y() - line_a.y()) * dy) / length_sq
        return QgsPointXY(line_a.x() + t * dx, line_a.y() + t * dy)

    def _identify_line_feature(self, layer, map_point):
        canvas = iface.mapCanvas()
        project_crs = canvas.mapSettings().destinationCrs()
        layer_crs = layer.crs()
        tol_mu = canvas.mapUnitsPerPixel() * 10
        map_point_xy = QgsPointXY(map_point.x(), map_point.y())
        map_point_shifted_xy = QgsPointXY(map_point.x() + tol_mu, map_point.y())
        try:
            if project_crs != layer_crs:
                transform = QgsCoordinateTransform(project_crs, layer_crs, QgsProject.instance())
                click_layer_point = transform.transform(map_point_xy)
                shifted_layer_point = transform.transform(map_point_shifted_xy)
            else:
                click_layer_point = map_point_xy
                shifted_layer_point = map_point_shifted_xy
        except Exception:
            return None
        tol_layer = math.hypot(shifted_layer_point.x() - click_layer_point.x(), shifted_layer_point.y() - click_layer_point.y())
        if tol_layer <= 0:
            tol_layer = tol_mu
        point_geom = QgsGeometry.fromPointXY(click_layer_point)
        search_rect = QgsRectangle(click_layer_point.x() - tol_layer, click_layer_point.y() - tol_layer, click_layer_point.x() + tol_layer, click_layer_point.y() + tol_layer)
        request = QgsFeatureRequest().setFilterRect(search_rect)
        best_feature, best_distance = None, None
        for feat in layer.getFeatures(request):
            geom = feat.geometry()
            if not geom or geom.isEmpty():
                continue
            dist = geom.distance(point_geom)
            if best_distance is None or dist < best_distance:
                best_distance = dist
                best_feature = feat
        if best_feature is not None and best_distance is not None and best_distance <= tol_layer:
            return best_feature
        return None

    def _apply_ab_points(self, point_a, point_b):
        dx = point_b.x() - point_a.x()
        dy = point_b.y() - point_a.y()
        angle_deg = math.degrees(math.atan2(dy, dx))
        corrected_angle = 90 - angle_deg
        self.ax_input.setText(f"{point_a.x():.3f}")
        self.ay_input.setText(f"{point_a.y():.3f}")
        self.angle_input.setText(f"{corrected_angle:.3f}")

    def get_ab_points_work(self):
        return self.ab_point_a, self.ab_point_b

    def get_anchor_point_work(self):
        return self.anchor_point

    def get_anchor_rule(self):
        return self.anchor_rule_combo.currentData()

    def get_corridor_choice(self):
        return self.corridor_combo.currentData()

    def get_slide_along_line(self):
        return float(self.slide_spin.value())

    def get_mode3_align_target(self):
        return self.align_target_mode3

    def validatePage(self):
        try:
            mode = self.get_placement_mode()
            if mode == self.MODE_SPUITSPOOR:
                if self.spuitspoor_geom_work is None:
                    raise ValueError("Selecteer eerst een spuitspoor.")
                if self.anchor_point is None:
                    raise ValueError("Kies een uitlijnpunt op het spuitspoor.")
            elif mode == self.MODE_AB_EXISTING:
                if self.selected_line_layer is None:
                    raise ValueError("Kies eerst een AB-lijnlaag.")
                if self.ab_point_a is None or self.ab_point_b is None:
                    raise ValueError("Selecteer eerst een AB-lijn feature.")
                if self.anchor_point is None:
                    raise ValueError("Kies een plaatsingspunt (hoek) op de AB-lijn.")
            else:
                if self.ab_point_a is None or self.ab_point_b is None:
                    raise ValueError("Klik A en B om de AB-lijn te maken.")
            parse_float_text(self.ax_input.text(), "A-punt X", allow_negative=True)
            parse_float_text(self.ay_input.text(), "A-punt Y", allow_negative=True)
            parse_float_text(self.angle_input.text(), "Rotatiehoek (graden)", allow_negative=True)
            return True
        except Exception as e:
            QMessageBox.warning(self, "Invoerfout", str(e))
            return False



class NettoPagina(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Netto plots")

        layout = QFormLayout()
        self.netto_x_input = QLineEdit("0.0")
        self.netto_y_input = QLineEdit("0.0")
        self.netto_x_input.setPlaceholderText("Bijv. 0.20")
        self.netto_y_input.setPlaceholderText("Bijv. 0.20")

        layout.addRow("Netto aftrek X (m)", self.netto_x_input)
        layout.addRow("Netto aftrek Y (m)", self.netto_y_input)
        help_widget = create_help_widget(
            "Netto plots zijn de binnenmaten van een bruto plot.\n"
            "De netto aftrek X en Y worden aan beide kanten symmetrisch afgetrokken.",
            "netto.png"
        )

        page_layout = QVBoxLayout()
        page_layout.addWidget(help_widget)
        page_layout.addLayout(layout)
        self.setLayout(page_layout)

    def validatePage(self):
        try:
            netto_x = parse_float_text(self.netto_x_input.text(), "Netto aftrek X (m)")
            netto_y = parse_float_text(self.netto_y_input.text(), "Netto aftrek Y (m)")
            if netto_x < 0 or netto_y < 0:
                raise ValueError("Netto aftrek mag niet negatief zijn")

            wiz = self.wizard()
            cell_width = parse_float_text(wiz.page_basis.cell_width_input.text(), "Plotbreedte (m)")
            cell_length = parse_float_text(wiz.page_basis.cell_length_input.text(), "Plotlengte (m)")
            if (cell_width - 2 * netto_x) <= 0:
                raise ValueError("Netto aftrek X is te groot: netto breedte moet groter zijn dan 0")
            if (cell_length - 2 * netto_y) <= 0:
                raise ValueError("Netto aftrek Y is te groot: netto lengte moet groter zijn dan 0")
            return True
        except Exception as e:
            QMessageBox.warning(self, "Invoerfout", str(e))
            return False


class ProefveldblokPagina(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Proefblok")

        layout = QFormLayout()
        self.proefveld_marge_x_input = QLineEdit("0.0")
        self.proefveld_marge_y_input = QLineEdit("0.0")
        self.proefveld_marge_x_input.setPlaceholderText("Bijv. 0.50")
        self.proefveld_marge_y_input.setPlaceholderText("Bijv. 0.50")

        layout.addRow("X-marge proefblok (m)", self.proefveld_marge_x_input)
        layout.addRow("Y-marge proefblok (m)", self.proefveld_marge_y_input)
        help_widget = create_help_widget(
            "Proefblok is één geroteerde omkadering om alle plots heen.\n"
            "X-marge en Y-marge voegen ruimte toe tussen buitenste plots en de rand.",
            "proefblok.png"
        )

        page_layout = QVBoxLayout()
        page_layout.addWidget(help_widget)
        page_layout.addLayout(layout)
        self.setLayout(page_layout)

    def validatePage(self):
        try:
            marge_x = parse_float_text(self.proefveld_marge_x_input.text(), "X-marge proefblok (m)")
            marge_y = parse_float_text(self.proefveld_marge_y_input.text(), "Y-marge proefblok (m)")
            if marge_x < 0 or marge_y < 0:
                raise ValueError("Marges mogen niet negatief zijn")
            return True
        except Exception as e:
            QMessageBox.warning(self, "Invoerfout", str(e))
            return False



class NummeringPagina(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Nummering")

        root = QVBoxLayout()

        start_box = QGroupBox("Nummeringsstart")
        start_layout = QVBoxLayout()
        self.start_linksboven = QRadioButton("Linksboven")
        self.start_rechtsboven = QRadioButton("Rechtsboven")
        self.start_linksonder = QRadioButton("Linksonder")
        self.start_rechtsonder = QRadioButton("Rechtsonder")
        self.start_linksboven.setChecked(True)
        for btn in [self.start_linksboven, self.start_rechtsboven, self.start_linksonder, self.start_rechtsonder]:
            start_layout.addWidget(btn)
        start_box.setLayout(start_layout)

        order_box = QGroupBox("Telvolgorde")
        order_layout = QVBoxLayout()
        self.order_row = QRadioButton("Rij voor rij")
        self.order_col = QRadioButton("Kolom voor kolom")
        self.order_row.setChecked(True)
        order_layout.addWidget(self.order_row)
        order_layout.addWidget(self.order_col)
        order_box.setLayout(order_layout)

        style_box = QGroupBox("Nummerstijl (Z-patroon rij-voor-rij of slingerend)")
        style_layout = QVBoxLayout()
        self.style_normal = QRadioButton("Z-patroon")
        self.style_snake = QRadioButton("Slingerend")
        self.style_normal.setChecked(True)
        style_layout.addWidget(self.style_normal)
        style_layout.addWidget(self.style_snake)
        style_box.setLayout(style_layout)

        root.addWidget(start_box)
        root.addWidget(order_box)
        root.addWidget(style_box)
        self.setLayout(root)


# -------------------------
# Wizard hoofdklasse
# -------------------------
class GridWizard(QWizard):
    PAGE_BASIS = 0
    PAGE_TUSSENRUIMTE = 1
    PAGE_NETTO = 2
    PAGE_PROEFVELDBLOK = 3
    PAGE_ORIENTATIE = 4
    PAGE_NUMMERING = 5

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Kasper's proefveld tekentool")
        self.setMinimumWidth(560)

        self.setButtonText(QWizard.BackButton, "Vorige")
        self.setButtonText(QWizard.NextButton, "Volgende")
        self.setButtonText(QWizard.CancelButton, "Annuleer")
        self.setButtonText(QWizard.FinishButton, "Genereer plots")

        self.map_tool = None
        self.point_clicks = []
        self.settings = QSettings("gridtool", "advanced_grid_generator_wizard")
        self.preview_layer = {}

        self.page_basis = BasisPagina()
        self.page_tussenruimte = TussenruimtePagina()
        self.page_netto = NettoPagina()
        self.page_proefveldblok = ProefveldblokPagina()
        self.page_orientatie = OrientatiePagina(self)
        self.page_nummering = NummeringPagina()

        self.setPage(self.PAGE_BASIS, self.page_basis)
        self.setPage(self.PAGE_TUSSENRUIMTE, self.page_tussenruimte)
        self.setPage(self.PAGE_NETTO, self.page_netto)
        self.setPage(self.PAGE_PROEFVELDBLOK, self.page_proefveldblok)
        self.setPage(self.PAGE_ORIENTATIE, self.page_orientatie)
        self.setPage(self.PAGE_NUMMERING, self.page_nummering)
        self.load_settings()
        self.destroyed.connect(lambda *_: self._remove_preview_layer())

    def nextId(self):
        current_id = self.currentId()
        if current_id == self.PAGE_BASIS:
            if self.page_basis.spacing_enabled_checkbox.isChecked():
                return self.PAGE_TUSSENRUIMTE
            if self.page_basis.make_netto_checkbox.isChecked():
                return self.PAGE_NETTO
            if self.page_basis.make_proefveld_checkbox.isChecked():
                return self.PAGE_PROEFVELDBLOK
            return self.PAGE_ORIENTATIE
        if current_id == self.PAGE_TUSSENRUIMTE:
            if self.page_basis.make_netto_checkbox.isChecked():
                return self.PAGE_NETTO
            if self.page_basis.make_proefveld_checkbox.isChecked():
                return self.PAGE_PROEFVELDBLOK
            return self.PAGE_ORIENTATIE
        if current_id == self.PAGE_NETTO:
            if self.page_basis.make_proefveld_checkbox.isChecked():
                return self.PAGE_PROEFVELDBLOK
            return self.PAGE_ORIENTATIE
        if current_id == self.PAGE_PROEFVELDBLOK:
            return self.PAGE_ORIENTATIE
        if current_id == self.PAGE_ORIENTATIE:
            return self.PAGE_NUMMERING
        return -1

    def _should_validate_netto(self):
        return self.page_basis.make_netto_checkbox.isChecked()

    def _should_validate_proefveldblok(self):
        return self.page_basis.make_proefveld_checkbox.isChecked()

    def _disconnect_maptool_signal(self):
        if self.map_tool:
            try:
                self.map_tool.canvasClicked.disconnect()
            except TypeError:
                pass

    def _unset_maptool(self):
        if self.map_tool:
            iface.mapCanvas().unsetMapTool(self.map_tool)

    def get_start_corner(self):
        if self.page_nummering.start_rechtsboven.isChecked():
            return "rechtsboven"
        if self.page_nummering.start_linksonder.isChecked():
            return "linksonder"
        if self.page_nummering.start_rechtsonder.isChecked():
            return "rechtsonder"
        return "linksboven"

    def get_order_mode(self):
        return "kolom" if self.page_nummering.order_col.isChecked() else "rij"

    def get_number_style(self):
        return "slingerend" if self.page_nummering.style_snake.isChecked() else "normaal"

    def get_work_crs(self):
        crs_text = self.page_basis.crs_combo.currentData()
        return QgsProject.instance().crs() if crs_text == "project" else QgsCoordinateReferenceSystem(crs_text)

    def load_settings(self):
        p1 = self.page_basis
        p2 = self.page_tussenruimte
        p3 = self.page_orientatie
        p_n = self.page_netto
        p_b = self.page_proefveldblok

        try:
            crs_idx = int(self.settings.value("crs_index", 0))
        except (TypeError, ValueError):
            crs_idx = 0
        if 0 <= crs_idx < p1.crs_combo.count():
            p1.crs_combo.setCurrentIndex(crs_idx)

        p1.cell_length_input.setText(str(self.settings.value("cell_length", "9")))
        p1.cell_width_input.setText(str(self.settings.value("cell_width", "3")))
        p1.num_rows_input.setText(str(self.settings.value("num_rows", "10")))
        p1.num_columns_input.setText(str(self.settings.value("num_columns", "4")))
        p1.proefcode_input.setText(str(self.settings.value("proefcode", "")))
        p1.spacing_enabled_checkbox.setChecked(str(self.settings.value("spacing_enabled", "true")).lower() == "true")
        p1.make_netto_checkbox.setChecked(str(self.settings.value("make_netto", "true")).lower() == "true")
        p1.make_proefveld_checkbox.setChecked(str(self.settings.value("make_proefveldblok", "true")).lower() == "true")
        saved_output_mode = str(self.settings.value("output_mode", "combined"))
        idx_out = p1.output_mode_combo.findData(saved_output_mode)
        p1.output_mode_combo.setCurrentIndex(idx_out if idx_out >= 0 else 0)

        use_constant = str(self.settings.value("spacing_mode", "constant")) == "constant"
        p2.mode_constant.setChecked(use_constant)
        p2.mode_pattern.setChecked(not use_constant)
        p2.spacing_x_input.setText(str(self.settings.value("spacing_x", "0.25")))
        p2.spacing_y_input.setText(str(self.settings.value("spacing_y", "3")))

        pattern_x_json = str(self.settings.value("pattern_x_json", ""))
        pattern_y_json = str(self.settings.value("pattern_y_json", ""))

        if pattern_x_json:
            try:
                data_x = json.loads(pattern_x_json)
                p2._set_pattern_x_tuples([(float(item["v"]), int(item["n"])) for item in data_x])
            except Exception:
                p2._set_pattern_x_tuples([(0.0, 1)])
        else:
            old_pattern_x = str(self.settings.value("pattern_x", "")).strip()
            if old_pattern_x:
                try:
                    expanded_x = parse_spacing_pattern(old_pattern_x, "Patroon kolomtussenruimte")
                    tuples_x = [(expanded_x[0], len(expanded_x))] if expanded_x else [(0.0, 1)]
                    p2._set_pattern_x_tuples(tuples_x)
                except Exception:
                    p2._set_pattern_x_tuples([(0.0, 1)])

        if pattern_y_json:
            try:
                data_y = json.loads(pattern_y_json)
                p2._set_pattern_y_tuples([(float(item["v"]), int(item["n"])) for item in data_y])
            except Exception:
                p2._set_pattern_y_tuples([(0.0, 1)])
        else:
            old_pattern_y = str(self.settings.value("pattern_y", "")).strip()
            if old_pattern_y:
                try:
                    expanded_y = parse_spacing_pattern(old_pattern_y, "Patroon rijtussenruimte")
                    tuples_y = [(expanded_y[0], len(expanded_y))] if expanded_y else [(0.0, 1)]
                    p2._set_pattern_y_tuples(tuples_y)
                except Exception:
                    p2._set_pattern_y_tuples([(0.0, 1)])

        p2._update_mode_ui()

        placement_mode = str(self.settings.value("placement_mode", "ab_click"))
        p3.mode_spuitspoor.setChecked(placement_mode == "spuitspoor")
        p3.mode_ab_existing.setChecked(placement_mode == "ab_existing")
        p3.mode_ab_click.setChecked(placement_mode not in ("spuitspoor", "ab_existing"))

        saved_anchor_rule = str(self.settings.value("anchor_rule", "bruto_left_edge_on_line"))
        idx_rule = p3.anchor_rule_combo.findData(saved_anchor_rule)
        p3.anchor_rule_combo.setCurrentIndex(idx_rule if idx_rule >= 0 else 0)

        saved_corridor = self.settings.value("anchor_corridor", "middle")
        idx_corr = p3.corridor_combo.findData(saved_corridor)
        if idx_corr >= 0:
            p3.corridor_combo.setCurrentIndex(idx_corr)

        p3.ax_input.setText(str(self.settings.value("start_x", "")))
        p3.ay_input.setText(str(self.settings.value("start_y", "")))
        p3.angle_input.setText(str(self.settings.value("angle", "0")))

        p3._refresh_line_layers()
        saved_line_layer = str(self.settings.value("line_layer_id", ""))
        if saved_line_layer:
            idx = p3.line_layer_combo.findData(saved_line_layer)
            if idx >= 0:
                p3.line_layer_combo.setCurrentIndex(idx)

        saved_line_fid = self.settings.value("line_feature_id", None)
        if saved_line_fid is not None:
            p3.selected_line_label.setText(f"AB-lijn geselecteerd: feature id {saved_line_fid}")

        anchor_x_text = str(self.settings.value("anchor_x", ""))
        anchor_y_text = str(self.settings.value("anchor_y", ""))
        if anchor_x_text and anchor_y_text:
            try:
                p3.anchor_point = QgsPointXY(float(anchor_x_text), float(anchor_y_text))
                p3.anchor_label.setText(f"Plaatsingspunt (hoek): X={p3.anchor_point.x():.3f}, Y={p3.anchor_point.y():.3f}")
                p3.spuit_anchor_label.setText(f"Uitlijnpunt: X={p3.anchor_point.x():.3f}, Y={p3.anchor_point.y():.3f}")
            except ValueError:
                p3.anchor_point = None
                p3.anchor_label.setText("Nog geen plaatsingspunt (hoek) gekozen")

        p3.slide_spin.setValue(0.0)
        mode3_align = str(self.settings.value("mode3_align_target", "bruto"))
        p3.align_proefveld_radio.setChecked(mode3_align == "proefblok")
        p3.align_bruto_radio.setChecked(mode3_align != "proefblok")
        p3._update_mode_ui()

        start_corner = str(self.settings.value("start_corner", "linksboven"))
        if start_corner == "rechtsboven":
            self.page_nummering.start_rechtsboven.setChecked(True)
        elif start_corner == "linksonder":
            self.page_nummering.start_linksonder.setChecked(True)
        elif start_corner == "rechtsonder":
            self.page_nummering.start_rechtsonder.setChecked(True)
        else:
            self.page_nummering.start_linksboven.setChecked(True)

        order_mode = str(self.settings.value("order_mode", "rij"))
        self.page_nummering.order_col.setChecked(order_mode == "kolom")
        self.page_nummering.order_row.setChecked(order_mode != "kolom")

        make_netto = str(self.settings.value("make_netto", "false")).lower() == "true"
        p1.make_netto_checkbox.setChecked(make_netto)
        p_n.netto_x_input.setText(str(self.settings.value("netto_x", "0.0")))
        p_n.netto_y_input.setText(str(self.settings.value("netto_y", "0.0")))

        make_proefblok = str(self.settings.value("make_proefveldblok", "false")).lower() == "true"
        p1.make_proefveld_checkbox.setChecked(make_proefblok)
        p_b.proefveld_marge_x_input.setText(str(self.settings.value("proefveld_marge_x", "0.0")))
        p_b.proefveld_marge_y_input.setText(str(self.settings.value("proefveld_marge_y", "0.0")))

        style = str(self.settings.value("number_style", "normaal"))
        self.page_nummering.style_snake.setChecked(style == "slingerend")
        self.page_nummering.style_normal.setChecked(style != "slingerend")

    def save_settings(self):
        p1 = self.page_basis
        p2 = self.page_tussenruimte
        p3 = self.page_orientatie
        p_n = self.page_netto
        p_b = self.page_proefveldblok

        self.settings.setValue("crs_index", p1.crs_combo.currentIndex())
        self.settings.setValue("cell_length", p1.cell_length_input.text())
        self.settings.setValue("cell_width", p1.cell_width_input.text())
        self.settings.setValue("num_rows", p1.num_rows_input.text())
        self.settings.setValue("num_columns", p1.num_columns_input.text())
        self.settings.setValue("proefcode", p1.proefcode_input.text())
        self.settings.setValue("spacing_enabled", p1.spacing_enabled_checkbox.isChecked())
        self.settings.setValue("make_netto", p1.make_netto_checkbox.isChecked())
        self.settings.setValue("make_proefveldblok", p1.make_proefveld_checkbox.isChecked())
        self.settings.setValue("output_mode", p1.output_mode_combo.currentData())

        self.settings.setValue("spacing_mode", "constant" if p2.mode_constant.isChecked() else "pattern")
        self.settings.setValue("spacing_x", p2.spacing_x_input.text())
        self.settings.setValue("spacing_y", p2.spacing_y_input.text())
        self.settings.setValue("pattern_x_json", json.dumps([{"v": v, "n": n} for v, n in p2.pattern_x_tuples]))
        self.settings.setValue("pattern_y_json", json.dumps([{"v": v, "n": n} for v, n in p2.pattern_y_tuples]))

        self.settings.setValue("placement_mode", p3.get_placement_mode())
        self.settings.setValue("line_layer_id", p3.line_layer_combo.currentData())
        self.settings.setValue("line_feature_id", p3.selected_line_feature_id)
        self.settings.setValue("anchor_rule", p3.get_anchor_rule())
        self.settings.setValue("anchor_corridor", p3.get_corridor_choice())
        self.settings.setValue("slide_along_line_m", 0.0)
        self.settings.setValue("mode3_align_target", p3.get_mode3_align_target())
        self.settings.setValue("anchor_x", "" if p3.anchor_point is None else f"{p3.anchor_point.x()}")
        self.settings.setValue("anchor_y", "" if p3.anchor_point is None else f"{p3.anchor_point.y()}")

        self.settings.setValue("start_x", p3.ax_input.text())
        self.settings.setValue("start_y", p3.ay_input.text())
        self.settings.setValue("angle", p3.angle_input.text())

        self.settings.setValue("start_corner", self.get_start_corner())
        self.settings.setValue("order_mode", self.get_order_mode())
        self.settings.setValue("number_style", self.get_number_style())

        self.settings.setValue("make_netto", p1.make_netto_checkbox.isChecked())
        self.settings.setValue("netto_x", p_n.netto_x_input.text())
        self.settings.setValue("netto_y", p_n.netto_y_input.text())
        self.settings.setValue("make_proefveldblok", p1.make_proefveld_checkbox.isChecked())
        self.settings.setValue("proefveld_marge_x", p_b.proefveld_marge_x_input.text())
        self.settings.setValue("proefveld_marge_y", p_b.proefveld_marge_y_input.text())


    def _remove_preview_layer(self):
        if not isinstance(self.preview_layer, dict):
            return
        for lyr in list(self.preview_layer.values()):
            if lyr is not None:
                try:
                    QgsProject.instance().removeMapLayer(lyr.id())
                except Exception:
                    pass
        self.preview_layer = {}

    def _ensure_preview_layers(self, crs, proefcode_sanitized):
        if not isinstance(self.preview_layer, dict):
            self.preview_layer = {}
        if self.preview_layer:
            return
        self.preview_layer["proefblok"] = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_preview_proefblok", "memory")
        self.preview_layer["bruto"] = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_preview_bruto", "memory")
        self.preview_layer["netto"] = QgsVectorLayer(f"Polygon?crs={crs.authid()}", f"{proefcode_sanitized}_preview_netto", "memory")
        for key in ("proefblok", "bruto", "netto"):
            lyr = self.preview_layer[key]
            lyr.dataProvider().addAttributes([QgsField("kind", QVariant.String)])
            lyr.updateFields()
            apply_preview_style(lyr, key)
            QgsProject.instance().addMapLayer(lyr)

    def _set_preview_layer_features(self, layer, geoms, kind):
        if layer is None:
            return

        provider = layer.dataProvider()
        safe_geoms = [g for g in (geoms or []) if g is not None and not g.isEmpty()]
        existing_ids = [f.id() for f in layer.getFeatures()]

        feats = []
        for geom in safe_geoms:
            feat = QgsFeature(layer.fields())
            feat.setGeometry(geom)
            feat.setAttribute("kind", kind)
            feats.append(feat)

        try:
            with edit(layer):
                if existing_ids:
                    layer.deleteFeatures(existing_ids)
                if feats:
                    layer.addFeatures(feats)
        except Exception:
            if existing_ids:
                provider.deleteFeatures(existing_ids)
            if feats:
                provider.addFeatures(feats)

        layer.updateExtents()
        layer.triggerRepaint()

    def update_preview_layer(self):
        try:
            p1 = self.page_basis
            p2 = self.page_tussenruimte
            p3 = self.page_orientatie
            p_n = self.page_netto
            p_b = self.page_proefveldblok
            work_crs = self.get_work_crs()
            if not work_crs.isValid():
                return
            cell_length = parse_float_text(p1.cell_length_input.text(), "Plotlengte (m)")
            cell_width = parse_float_text(p1.cell_width_input.text(), "Plotbreedte (m)")
            rows = parse_int_text(p1.num_rows_input.text(), "Aantal kolommen", min_value=1)
            cols = parse_int_text(p1.num_columns_input.text(), "Aantal rijen", min_value=1)
            proefcode_sanitized = sanitize_proefcode(p1.proefcode_input.text().strip() or "grid")

            if p1.spacing_enabled_checkbox.isChecked():
                spacing_x_pattern = expand_pattern_tuples(p2.pattern_x_tuples) if not p2.mode_constant.isChecked() else [parse_float_text(p2.spacing_x_input.text(), "Kolomtussenruimte")]
                spacing_y_pattern = expand_pattern_tuples(p2.pattern_y_tuples) if not p2.mode_constant.isChecked() else [parse_float_text(p2.spacing_y_input.text(), "Rijtussenruimte")]
            else:
                spacing_x_pattern, spacing_y_pattern = [0.0], [0.0]

            make_netto = p1.make_netto_checkbox.isChecked()
            make_proefveldblok = p1.make_proefveld_checkbox.isChecked()
            output_mode = normalize_output_mode(p1.output_mode_combo.currentData())
            debug_log(f"[PREVIEW] output_mode={output_mode}")
            netto_x = parse_float_text(p_n.netto_x_input.text(), "Netto aftrek X (m)") if make_netto else 0.0
            netto_y = parse_float_text(p_n.netto_y_input.text(), "Netto aftrek Y (m)") if make_netto else 0.0
            margin_x = parse_float_text(p_b.proefveld_marge_x_input.text(), "X-marge proefblok (m)") if make_proefveldblok else 0.0
            margin_y = parse_float_text(p_b.proefveld_marge_y_input.text(), "Y-marge proefblok (m)") if make_proefveldblok else 0.0

            mode = p3.get_placement_mode()
            anchor_work = p3.get_anchor_point_work()
            corridor_choice = p3.get_corridor_choice()
            shift_dx = shift_dy = 0.0
            slide_m = 0.0

            if mode == OrientatiePagina.MODE_SPUITSPOOR:
                if p3.spuitspoor_geom_work is None or anchor_work is None:
                    return
                angle = angle_for_spuitspoor_mode(p3.spuitspoor_geom_work, anchor_work)
                start_x, start_y = anchor_work.x(), anchor_work.y()
                ref_origin = anchor_work
                ref_geom = p3.spuitspoor_geom_work
                rule = p3.get_anchor_rule()
                slide_m = p3.get_slide_along_line()
            elif mode == OrientatiePagina.MODE_AB_EXISTING:
                if p3.selected_line_layer is None or p3.selected_line_feature_id is None or anchor_work is None:
                    return
                ref_geom = p3._transform_geom_to_work(p3.selected_line_layer.getFeature(p3.selected_line_feature_id).geometry(), p3.selected_line_layer.crs())
                angle = angle_from_line_geometry(ref_geom, anchor_work)
                start_x = parse_float_text(p3.ax_input.text(), "A-punt X", allow_negative=True)
                start_y = parse_float_text(p3.ay_input.text(), "A-punt Y", allow_negative=True)
                ref_origin = anchor_work

                align_target = p3.get_mode3_align_target()
                shift_dx, shift_dy = compute_corner_anchor_shift(
                    anchor_point=anchor_work,
                    ref_origin=ref_origin,
                    angle=angle,
                    start_x=start_x,
                    start_y=start_y,
                    cell_width=cell_width,
                    cell_length=cell_length,
                    rows=rows,
                    cols=cols,
                    spacing_x_pattern=spacing_x_pattern,
                    spacing_y_pattern=spacing_y_pattern,
                    start_corner=self.get_start_corner(),
                    align_target=align_target,
                    proefveld_marge_x=margin_x,
                    proefveld_marge_y=margin_y
                )
            else:
                if p3.get_ab_points_work()[0] is None:
                    return
                angle = parse_float_text(p3.angle_input.text(), "Rotatiehoek (graden)", allow_negative=True)
                start_x = parse_float_text(p3.ax_input.text(), "A-punt X", allow_negative=True)
                start_y = parse_float_text(p3.ay_input.text(), "A-punt Y", allow_negative=True)
                ref_origin = anchor_work
                ref_geom = None
                rule = "bruto_left_edge_on_line"
                anchor_work = None

            if mode == OrientatiePagina.MODE_SPUITSPOOR and anchor_work is not None and ref_origin is not None:
                if ref_geom is None:
                    ref_geom = QgsGeometry.fromPolylineXY([ref_origin, QgsPointXY(ref_origin.x() + 100.0, ref_origin.y())])
                ref_geom_grid = QgsGeometry(ref_geom)
                ref_geom_grid.translate(-ref_origin.x(), -ref_origin.y())
                ref_geom_grid.rotate(-angle, QgsPointXY(0, 0))
                ref_geom_grid.translate(ref_origin.x(), ref_origin.y())
                snap_axis = auto_snap_axis_for_line(ref_geom_grid)
                bb = ref_geom_grid.boundingBox()
                target_line_value = (bb.yMinimum() + bb.yMaximum()) / 2.0 if snap_axis == "y" else (bb.xMinimum() + bb.xMaximum()) / 2.0
                start_grid = rotate_point(QgsPointXY(start_x, start_y), ref_origin, -angle)
                x_positions = build_axis_positions(start_grid.x(), cell_width, cols, spacing_x_pattern)
                y_positions = build_axis_positions(start_grid.y(), cell_length, rows, spacing_y_pattern)
                object_value = compute_anchor_object_value(rule, snap_axis, x_positions, y_positions, cell_width, cell_length, margin_x, margin_y, spacing_x_pattern, spacing_y_pattern, corridor_choice)
                delta = target_line_value - object_value
                if snap_axis == "y":
                    shift_dy = delta
                else:
                    shift_dx = delta

            if mode == OrientatiePagina.MODE_SPUITSPOOR and slide_m != 0.0 and p3.spuitspoor_geom_work is not None:
                pa, pb = line_endpoints_from_geometry(p3.spuitspoor_geom_work)
                if pa is not None and pb is not None:
                    dx = pb.x() - pa.x()
                    dy = pb.y() - pa.y()
                    line_len = math.hypot(dx, dy)
                    if line_len > 0:
                        start_x += (dx / line_len) * slide_m
                        start_y += (dy / line_len) * slide_m

            payload = build_final_geometries(
                cell_length, cell_width, rows, cols, start_x, start_y, angle,
                spacing_x_pattern, spacing_y_pattern,
                self.get_start_corner(), self.get_order_mode(), self.get_number_style(),
                make_netto, netto_x, netto_y, make_proefveldblok, margin_x, margin_y,
                shift_dx, shift_dy
            )

            self._ensure_preview_layers(work_crs, proefcode_sanitized)
            self._set_preview_layer_features(self.preview_layer["bruto"], [g for _, _, _, g in payload["bruto_items"]], "bruto")

            # Houd preview-gedrag expliciet gelijk voor beide output-modi.
            if output_mode == "combined":
                netto_geoms = [g for _, _, _, g in payload["netto_items"]] if make_netto else []
            else:
                netto_geoms = [g for _, _, _, g in payload["netto_items"]] if make_netto else []
            self._set_preview_layer_features(self.preview_layer["netto"], netto_geoms, "netto")

            proef_geoms = [payload["proefveld_geom"]] if make_proefveldblok and payload["proefveld_geom"] is not None else []
            self._set_preview_layer_features(self.preview_layer["proefblok"], proef_geoms, "proefblok")
        except Exception:
            return

    def reject(self):
        self._disconnect_maptool_signal()
        self._unset_maptool()
        self.save_settings()
        self._remove_preview_layer()
        super().reject()

    def accept(self):
        if self.generate_grid():
            self.save_settings()
            self._remove_preview_layer()
            super().accept()

    def closeEvent(self, event):
        self._disconnect_maptool_signal()
        self._unset_maptool()
        self.save_settings()
        self._remove_preview_layer()
        super().closeEvent(event)

    def generate_grid(self):
        try:
            # Forceer validatie van alle stappen voordat er gegenereerd wordt.
            if not self.page_basis.validatePage():
                self.setCurrentPage(self.page_basis)
                return False
            if self.page_basis.spacing_enabled_checkbox.isChecked() and not self.page_tussenruimte.validatePage():
                self.setCurrentPage(self.page_tussenruimte)
                return False
            if not self.page_orientatie.validatePage():
                self.setCurrentPage(self.page_orientatie)
                return False
            if self._should_validate_netto() and not self.page_netto.validatePage():
                self.setCurrentPage(self.page_netto)
                return False
            if self._should_validate_proefveldblok() and not self.page_proefveldblok.validatePage():
                self.setCurrentPage(self.page_proefveldblok)
                return False
            if not self.page_nummering.validatePage():
                self.setCurrentPage(self.page_nummering)
                return False

            p1 = self.page_basis
            p2 = self.page_tussenruimte
            p3 = self.page_orientatie
            p_n = self.page_netto
            p_b = self.page_proefveldblok

            work_crs = self.get_work_crs()
            if not work_crs.isValid():
                raise ValueError("Ongeldig coördinatensysteem geselecteerd")

            cell_length = parse_float_text(p1.cell_length_input.text(), "Plotlengte (m)")
            cell_width = parse_float_text(p1.cell_width_input.text(), "Plotbreedte (m)")
            rows = parse_int_text(p1.num_rows_input.text(), "Aantal rijen", min_value=1)
            cols = parse_int_text(p1.num_columns_input.text(), "Aantal kolommen", min_value=1)
            proefcode = p1.proefcode_input.text().strip()
            proefcode_sanitized = sanitize_proefcode(proefcode)

            if p1.spacing_enabled_checkbox.isChecked():
                if p2.mode_constant.isChecked():
                    spacing_x_pattern = resolve_spacing_pattern(True, p2.spacing_x_input.text(), "", "Kolomtussenruimte")
                    spacing_y_pattern = resolve_spacing_pattern(True, p2.spacing_y_input.text(), "", "Rijtussenruimte")
                else:
                    spacing_x_pattern = expand_pattern_tuples(p2.pattern_x_tuples)
                    spacing_y_pattern = expand_pattern_tuples(p2.pattern_y_tuples)
            else:
                spacing_x_pattern = [0.0]
                spacing_y_pattern = [0.0]

            make_netto = p1.make_netto_checkbox.isChecked()
            make_proefveldblok = p1.make_proefveld_checkbox.isChecked()
            output_mode = normalize_output_mode(p1.output_mode_combo.currentData())
            netto_x = parse_float_text(p_n.netto_x_input.text(), "Netto aftrek X (m)") if make_netto else 0.0
            netto_y = parse_float_text(p_n.netto_y_input.text(), "Netto aftrek Y (m)") if make_netto else 0.0
            proefveld_marge_x = parse_float_text(p_b.proefveld_marge_x_input.text(), "X-marge proefblok (m)") if make_proefveldblok else 0.0
            proefveld_marge_y = parse_float_text(p_b.proefveld_marge_y_input.text(), "Y-marge proefblok (m)") if make_proefveldblok else 0.0

            mode = p3.get_placement_mode()
            shift_dx = 0.0
            shift_dy = 0.0
            anchor_work = p3.get_anchor_point_work()
            corridor_choice = p3.get_corridor_choice()
            slide_m = 0.0

            if mode == OrientatiePagina.MODE_SPUITSPOOR:
                ref_geom = p3.spuitspoor_geom_work
                if ref_geom is None or anchor_work is None:
                    raise ValueError("Spuitspoor en anker zijn verplicht in spuitspoor-modus")
                angle = angle_for_spuitspoor_mode(ref_geom, anchor_work)
                start_x = anchor_work.x()
                start_y = anchor_work.y()
                ref_origin = anchor_work
                anchor_rule = p3.get_anchor_rule()
                slide_m = p3.get_slide_along_line()
            else:
                ab_a, _ab_b = p3.get_ab_points_work()
                start_x = parse_float_text(p3.ax_input.text(), "A-punt X", allow_negative=True)
                start_y = parse_float_text(p3.ay_input.text(), "A-punt Y", allow_negative=True)
                angle = parse_float_text(p3.angle_input.text(), "Rotatiehoek (graden)", allow_negative=True)
                ref_origin = ab_a
                ref_geom = None
                if mode == OrientatiePagina.MODE_AB_EXISTING:
                    ref_geom = p3._transform_geom_to_work(p3.selected_line_layer.getFeature(p3.selected_line_feature_id).geometry(), p3.selected_line_layer.crs())
                    angle = angle_from_line_geometry(ref_geom, anchor_work)
                    align_target = p3.get_mode3_align_target()
                    shift_dx, shift_dy = compute_corner_anchor_shift(
                        anchor_point=anchor_work,
                        ref_origin=anchor_work,
                        angle=angle,
                        start_x=start_x,
                        start_y=start_y,
                        cell_width=cell_width,
                        cell_length=cell_length,
                        rows=rows,
                        cols=cols,
                        spacing_x_pattern=spacing_x_pattern,
                        spacing_y_pattern=spacing_y_pattern,
                        start_corner=self.get_start_corner(),
                        align_target=align_target,
                        proefveld_marge_x=proefveld_marge_x,
                        proefveld_marge_y=proefveld_marge_y
                    )
                    anchor_work = None
                else:
                    anchor_work = None
                    anchor_rule = "bruto_left_edge_on_line"

            if make_netto:
                if (cell_width - 2 * netto_x) <= 0 or (cell_length - 2 * netto_y) <= 0:
                    raise ValueError("Netto aftrek is te groot")

            if mode == OrientatiePagina.MODE_SPUITSPOOR and anchor_work is not None and ref_origin is not None:
                if ref_geom is None:
                    ref_geom = QgsGeometry.fromPolylineXY([ref_origin, QgsPointXY(ref_origin.x() + 100.0, ref_origin.y())])
                ref_geom_grid = QgsGeometry(ref_geom)
                ref_geom_grid.translate(-ref_origin.x(), -ref_origin.y())
                ref_geom_grid.rotate(-angle, QgsPointXY(0, 0))
                ref_geom_grid.translate(ref_origin.x(), ref_origin.y())
                snap_axis = auto_snap_axis_for_line(ref_geom_grid)
                bbox = ref_geom_grid.boundingBox()
                target_line_value = (bbox.yMinimum() + bbox.yMaximum()) / 2.0 if snap_axis == "y" else (bbox.xMinimum() + bbox.xMaximum()) / 2.0

                start_grid = rotate_point(QgsPointXY(start_x, start_y), ref_origin, -angle)
                x_positions = build_axis_positions(start_grid.x(), cell_width, cols, spacing_x_pattern)
                y_positions = build_axis_positions(start_grid.y(), cell_length, rows, spacing_y_pattern)
                object_value = compute_anchor_object_value(anchor_rule, snap_axis, x_positions, y_positions, cell_width, cell_length, proefveld_marge_x, proefveld_marge_y, spacing_x_pattern, spacing_y_pattern, corridor_choice)
                delta = target_line_value - object_value
                if snap_axis == "y":
                    shift_dy = delta
                else:
                    shift_dx = delta

            if mode == OrientatiePagina.MODE_SPUITSPOOR and slide_m != 0.0 and p3.spuitspoor_geom_work is not None:
                pa, pb = line_endpoints_from_geometry(p3.spuitspoor_geom_work)
                if pa is not None and pb is not None:
                    dx = pb.x() - pa.x()
                    dy = pb.y() - pa.y()
                    line_len = math.hypot(dx, dy)
                    if line_len > 0:
                        start_x += (dx / line_len) * slide_m
                        start_y += (dy / line_len) * slide_m

            debug_log(f"[GRID] mode={mode}, output_mode={output_mode}, start_x={start_x:.3f}, start_y={start_y:.3f}, hoek={angle:.3f}")

            result = create_grid_layer(
                crs=work_crs,
                proefcode=proefcode,
                proefcode_sanitized=proefcode_sanitized,
                cell_length=cell_length,
                cell_width=cell_width,
                rows=rows,
                cols=cols,
                start_x=start_x,
                start_y=start_y,
                angle=angle,
                spacing_x_pattern=spacing_x_pattern,
                spacing_y_pattern=spacing_y_pattern,
                start_corner=self.get_start_corner(),
                order_mode=self.get_order_mode(),
                number_style=self.get_number_style(),
                make_netto=make_netto,
                netto_x=netto_x,
                netto_y=netto_y,
                make_proefveldblok=make_proefveldblok,
                proefveld_marge_x=proefveld_marge_x,
                proefveld_marge_y=proefveld_marge_y,
                shift_dx=shift_dx,
                shift_dy=shift_dy,
                output_mode=output_mode
            )

            bruto_extent = result["bruto_layer"].extent()
            debug_log(
                f"[GRID] bruto extent xmin={bruto_extent.xMinimum():.3f}, ymin={bruto_extent.yMinimum():.3f}, "
                f"xmax={bruto_extent.xMaximum():.3f}, ymax={bruto_extent.yMaximum():.3f}"
            )
            if result["proefveld_grid_bbox"] is not None and result["proefveld_kaart_bbox"] is not None:
                gb = result["proefveld_grid_bbox"]
                kb = result["proefveld_kaart_bbox"]
                debug_log(
                    f"[PROEFVELDBLOK] grid-bbox xmin={gb.xMinimum():.3f}, ymin={gb.yMinimum():.3f}, "
                    f"xmax={gb.xMaximum():.3f}, ymax={gb.yMaximum():.3f}"
                )
                debug_log(
                    f"[PROEFVELDBLOK] kaart-bbox xmin={kb.xMinimum():.3f}, ymin={kb.yMinimum():.3f}, "
                    f"xmax={kb.xMaximum():.3f}, ymax={kb.yMaximum():.3f}"
                )

            self.page_orientatie.slide_spin.setValue(0.0)
            self.save_settings()
            QMessageBox.information(
                self,
                "Succes",
                f"Genereerd: output-modus {'één laag' if output_mode == 'combined' else 'drie lagen'} met {result['plots_aantal']} bruto plots, "
                f"netto ({'aan' if make_netto else 'uit'}), proefblok ({'aan' if make_proefveldblok else 'uit'})"
            )
            return True
        except Exception as e:
            QMessageBox.critical(self, "Fout", f"Genereren mislukt: {str(e)}")
            return False


# Usage (inside QGIS Python Console)
wizard = GridWizard()
wizard.show()