import { Box, Card, Stack, Typography } from "@mui/material";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import ChatPanel from "../components/ai/ChatPanel";

export default function AssistantPage() {
  return (
    <Box>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <AutoAwesomeIcon color="primary" />
        <Typography variant="h5">Assistant</Typography>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Ask questions about your KPI data — answered with real SQL over DuckDB — and have it build
        dashboards or transform jobs for you.
      </Typography>
      <Card variant="outlined">
        <ChatPanel height="calc(100vh - 220px)" />
      </Card>
    </Box>
  );
}
