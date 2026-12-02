export type PageData = {
  /** Server-side validation error for the previous attempt; "" when none. */
  error: string;
  clientCenterUrl: string;
  docsUrl: string;
};

const EMPTY: PageData = { error: "", clientCenterUrl: "", docsUrl: "" };

const asString = (value: unknown): string =>
  typeof value === "string" ? value : "";

/**
 * Read the bootstrap blob the middleware embeds as
 * `<script type="application/json" id="page-data">`.
 */
export function readPageData(): PageData {
  const element = document.getElementById("page-data");
  if (!element?.textContent) {
    return EMPTY;
  }
  try {
    const parsed: unknown = JSON.parse(element.textContent);
    if (typeof parsed !== "object" || parsed === null) {
      return EMPTY;
    }
    const record = parsed as Record<string, unknown>;
    return {
      error: asString(record.error),
      clientCenterUrl: asString(record.clientCenterUrl),
      docsUrl: asString(record.docsUrl),
    };
  } catch {
    return EMPTY;
  }
}
