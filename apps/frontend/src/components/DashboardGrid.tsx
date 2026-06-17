import { ReactNode } from "react";
import GridLayout, { WidthProvider, type Layout } from "react-grid-layout";
import "react-grid-layout/css/styles.css";
import "react-resizable/css/styles.css";
import type { Widget } from "../api/types";

const RGL = WidthProvider(GridLayout);

/** Shared 12-column grid used by the dashboard viewer (static) and the builder (drag/resize).
 *  In editable mode, dragging/resizing emits the new {x,y,w,h} per widget via onLayoutChange.
 *  Dragging is constrained to a `.rgl-drag` handle so widget contents stay interactive. */
export default function DashboardGrid({
  widgets, cols = 12, rowHeight = 40, editable = false, onLayoutChange, renderItem,
}: {
  widgets: Widget[];
  cols?: number;
  rowHeight?: number;
  editable?: boolean;
  onLayoutChange?: (next: Record<string, { x: number; y: number; w: number; h: number }>) => void;
  renderItem: (w: Widget) => ReactNode;
}) {
  const layout: Layout[] = widgets.map((w) => ({
    i: w.id, x: w.grid.x, y: w.grid.y, w: w.grid.w, h: w.grid.h, minW: 2, minH: 2,
  }));

  return (
    <RGL
      className="layout"
      layout={layout}
      cols={cols}
      rowHeight={rowHeight}
      margin={[16, 16]}
      isDraggable={editable}
      isResizable={editable}
      draggableHandle=".rgl-drag"
      compactType="vertical"
      onLayoutChange={(l) => {
        if (!editable || !onLayoutChange) return;
        const next: Record<string, { x: number; y: number; w: number; h: number }> = {};
        l.forEach((it) => { next[it.i] = { x: it.x, y: it.y, w: it.w, h: it.h }; });
        onLayoutChange(next);
      }}
    >
      {widgets.map((w) => (
        <div key={w.id}>{renderItem(w)}</div>
      ))}
    </RGL>
  );
}
