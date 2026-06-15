import { api } from "./client";

export interface UiConfig {
  basemap_style_url: string | null;
}

let cached: Promise<UiConfig> | null = null;

/** Fetch runtime UI config once (basemap style, …). Cached for the session. */
export function getUiConfig(): Promise<UiConfig> {
  if (!cached) {
    cached = api
      .get<UiConfig>("/ui-config")
      .then((r) => r.data)
      .catch(() => ({ basemap_style_url: null }));
  }
  return cached;
}
