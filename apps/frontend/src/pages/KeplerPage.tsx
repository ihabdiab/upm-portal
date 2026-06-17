import { useEffect, useState } from "react";
import { Alert, Box, Button, Stack, Typography } from "@mui/material";
import PublicIcon from "@mui/icons-material/Public";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import { getUiConfig } from "../api/uiConfig";

const DEFAULT_KEPLER_URL = "http://localhost:8080";

/**
 * Kepler.gl "twin window" — embeds a locally-run kepler.gl container in an iframe for full
 * geospatial exploration. Explore-only for now (no export back into dashboards). The image
 * sends no X-Frame-Options/CSP, so it embeds cleanly:
 *   docker run --name keplergl -p 8080:8080 -d krishnakhadka/keplergl:latest
 */
export default function KeplerPage() {
  const [url, setUrl] = useState(DEFAULT_KEPLER_URL);

  useEffect(() => {
    getUiConfig().then((c: any) => setUrl(c.kepler_url || DEFAULT_KEPLER_URL)).catch(() => {});
  }, []);

  return (
    <Box sx={{ height: "calc(100vh - 116px)", display: "flex", flexDirection: "column" }}>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <PublicIcon color="primary" />
        <Typography variant="h5">Kepler.gl</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ flexGrow: 1 }}>
          Full kepler.gl exploration, embedded. Explore-only for now.
        </Typography>
        <Button size="small" endIcon={<OpenInNewIcon />} href={url} target="_blank" rel="noreferrer">
          Open in new tab
        </Button>
      </Stack>
      <Alert severity="info" sx={{ mb: 1 }}>
        Embedding <b>{url}</b>. Run it locally with{" "}
        <code>docker run -p 8080:8080 -d krishnakhadka/keplergl:latest</code> (set{" "}
        <code>UPM_KEPLER_URL</code> to change). Tip: export a table from <b>Catalog</b> and drag the
        CSV into Kepler to explore it here.
      </Alert>
      <Box sx={{ flexGrow: 1, border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden" }}>
        <iframe
          title="kepler.gl"
          src={url}
          style={{ width: "100%", height: "100%", border: 0 }}
          allow="clipboard-read; clipboard-write; fullscreen"
        />
      </Box>
    </Box>
  );
}
