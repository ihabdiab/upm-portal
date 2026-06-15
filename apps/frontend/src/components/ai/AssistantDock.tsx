import { useState } from "react";
import { Box, Drawer, Fab, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import CloseIcon from "@mui/icons-material/Close";
import OpenInFullIcon from "@mui/icons-material/OpenInFull";
import { useNavigate } from "react-router-dom";
import ChatPanel from "./ChatPanel";

/** Floating AI assistant available on every page (bottom-right), sharing ChatPanel with the
 *  full Assistant tab. The future "Jarvis" UX evolves from here. */
export default function AssistantDock() {
  const [open, setOpen] = useState(false);
  const nav = useNavigate();

  return (
    <>
      <Tooltip title="AI assistant">
        <Fab color="primary" onClick={() => setOpen(true)}
          sx={{ position: "fixed", bottom: 24, right: 24, zIndex: (t) => t.zIndex.drawer - 1 }}>
          <AutoAwesomeIcon />
        </Fab>
      </Tooltip>
      <Drawer anchor="right" open={open} onClose={() => setOpen(false)}
        PaperProps={{ sx: { width: { xs: "100%", sm: 440 } } }}>
        <Stack direction="row" alignItems="center" sx={{ p: 1, borderBottom: 1, borderColor: "divider" }}>
          <AutoAwesomeIcon color="primary" sx={{ mr: 1 }} />
          <Typography variant="subtitle1" sx={{ flexGrow: 1 }}>Assistant</Typography>
          <Tooltip title="Open full page">
            <IconButton size="small" onClick={() => { setOpen(false); nav("/assistant"); }}><OpenInFullIcon fontSize="small" /></IconButton>
          </Tooltip>
          <IconButton size="small" onClick={() => setOpen(false)}><CloseIcon fontSize="small" /></IconButton>
        </Stack>
        <Box sx={{ flexGrow: 1, minHeight: 0 }}>
          <ChatPanel height="calc(100vh - 53px)" />
        </Box>
      </Drawer>
    </>
  );
}
