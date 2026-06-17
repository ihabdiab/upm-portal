import { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { Box, Button, CircularProgress, Stack, Typography } from "@mui/material";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import EditIcon from "@mui/icons-material/Edit";
import { api } from "../api/client";
import type { DashboardOut } from "../api/types";
import WidgetRenderer from "../components/WidgetRenderer";
import DashboardGrid from "../components/DashboardGrid";
import { useAuth } from "../auth/AuthContext";

export default function DashboardViewPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { has } = useAuth();
  const [dash, setDash] = useState<DashboardOut | null>(null);

  useEffect(() => {
    api.get<DashboardOut>(`/dashboards/${id}`).then(({ data }) => setDash(data));
  }, [id]);

  if (!dash) return <CircularProgress />;

  const cols = dash.definition.layout?.cols ?? 12;
  const rowHeight = dash.definition.layout?.rowHeight ?? 40;

  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={2} sx={{ mb: 2 }}>
        <Button startIcon={<ArrowBackIcon />} onClick={() => nav("/dashboards")}>
          Back
        </Button>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>{dash.name}</Typography>
        {has("dashboard:author") && (
          <Button startIcon={<EditIcon />} onClick={() => nav(`/dashboards/${id}/edit`)}>Edit</Button>
        )}
      </Stack>

      <DashboardGrid
        widgets={dash.definition.widgets}
        cols={cols}
        rowHeight={rowHeight}
        renderItem={(w) => (
          <WidgetRenderer widget={w} height={w.grid.h * rowHeight + (w.grid.h - 1) * 16} />
        )}
      />
    </Box>
  );
}
