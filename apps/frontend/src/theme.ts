import { createTheme } from "@mui/material/styles";

// Soft-UI (Neumorphism) applied entirely through MUI theme overrides, so every page inherits
// it without per-page rewrites. Mid-tone background + dual soft shadows (light top-left, dark
// bottom-right) give surfaces a gentle extruded feel; inputs get an inset. Text stays dark and
// chip/button colors keep their hue, so WCAG contrast is preserved (Neumorphism's usual weak
// spot). Focus/error outlines on inputs are left to MUI so accessibility affordances survive.

const RAISED = "6px 6px 14px rgba(60,64,90,0.10), -6px -6px 14px rgba(255,255,255,0.75)";
const RAISED_HOVER = "8px 8px 18px rgba(60,64,90,0.14), -8px -8px 18px rgba(255,255,255,0.85)";
const INSET = "inset 2px 2px 5px rgba(60,64,90,0.12), inset -2px -2px 5px rgba(255,255,255,0.70)";

export const theme = createTheme({
  cssVariables: true,
  palette: {
    mode: "light",
    primary: { main: "#4355b9" },
    secondary: { main: "#00696e" },
    // Slightly lighter paper than the base so raised surfaces read against the canvas.
    background: { default: "#e6eaf3", paper: "#eef1f8" },
    success: { main: "#2e7d32" },
    warning: { main: "#b26a00" },
    error: { main: "#ba1a1a" },
    divider: "rgba(60, 64, 90, 0.10)",
  },
  shape: { borderRadius: 16 },
  typography: {
    fontFamily: "Inter, Roboto, system-ui, -apple-system, 'Segoe UI', sans-serif",
    h4: { fontWeight: 800, letterSpacing: -0.4 },
    h5: { fontWeight: 700, letterSpacing: -0.3 },
    h6: { fontWeight: 650 },
    subtitle1: { fontWeight: 600 },
    subtitle2: { fontWeight: 600 },
    button: { textTransform: "none", fontWeight: 600 },
  },
  components: {
    MuiPaper: {
      styleOverrides: {
        root: { backgroundImage: "none" },
        // Panels that use variant="outlined" (Knowledge, builder canvas) trade the hard
        // border for a soft raised surface.
        outlined: ({ theme: t }) => ({
          border: "1px solid transparent",
          boxShadow: RAISED,
          backgroundColor: t.palette.background.paper,
        }),
      },
    },
    MuiCard: {
      defaultProps: { elevation: 0 },
      styleOverrides: {
        root: ({ theme: t }) => ({
          border: "1px solid transparent",
          borderRadius: 18,
          backgroundColor: t.palette.background.paper,
          boxShadow: RAISED,
          transition: "box-shadow .18s ease, transform .18s ease",
          "&:hover": { boxShadow: RAISED_HOVER },
        }),
      },
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: { borderRadius: 12 },
        contained: {
          boxShadow: RAISED,
          "&:hover": { boxShadow: RAISED_HOVER },
        },
      },
    },
    MuiOutlinedInput: {
      styleOverrides: {
        root: ({ theme: t }) => ({
          borderRadius: 12,
          backgroundColor: t.palette.background.default,
          boxShadow: INSET,
          // Keep the notched outline for focus/error states, but mute the resting border.
          "& .MuiOutlinedInput-notchedOutline": { borderColor: "transparent" },
          "&:hover .MuiOutlinedInput-notchedOutline": { borderColor: "rgba(60,64,90,0.18)" },
        }),
      },
    },
    MuiChip: { styleOverrides: { root: { fontWeight: 500 } } },
    MuiTextField: { defaultProps: { size: "small" } },
    MuiTableCell: { styleOverrides: { head: { fontWeight: 650 } } },
    MuiTooltip: { defaultProps: { arrow: true } },
    MuiAppBar: {
      styleOverrides: { root: { boxShadow: "0 4px 18px rgba(60,64,90,0.06)" } },
    },
  },
});

// Stable palette for chart series.
export const SERIES_COLORS = [
  "#4355b9",
  "#e8710a",
  "#188038",
  "#9334e6",
  "#0288d1",
  "#d93025",
  "#f29900",
  "#00696e",
];
