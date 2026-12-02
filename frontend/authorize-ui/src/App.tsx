import { useState } from "react";
import type { FormEvent } from "react";

import { AriesLogo } from "./AriesLogo";
import { buildAuthorizeUrl, validateClientId } from "./clientId";
import { readPageData } from "./pageData";

const INPUT_ID = "client_id";
const ERROR_ID = "client_id-error";

function ErrorIcon() {
  return (
    <svg
      className="banner__icon"
      viewBox="0 0 20 20"
      fill="currentColor"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M10 1.667A8.333 8.333 0 1 0 10 18.333 8.333 8.333 0 0 0 10 1.667Zm0 4.166a.833.833 0 0 1 .833.834v4.166a.833.833 0 0 1-1.666 0V6.667A.833.833 0 0 1 10 5.833Zm0 8.334a1.042 1.042 0 1 1 0-2.084 1.042 1.042 0 0 1 0 2.084Z" />
    </svg>
  );
}

export function App() {
  const [pageData] = useState(readPageData);
  const [clientId, setClientId] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = clientId.trim();
    const error = validateClientId(value);
    if (error) {
      setFieldError(error);
      return;
    }
    setFieldError(null);
    window.location.assign(buildAuthorizeUrl(window.location.search, value));
  };

  return (
    <div className="page">
      <div className="brand">
        <AriesLogo className="brand__logo" />
      </div>

      <main className="panel">
        <div className="panel__column">
          {pageData.error ? (
            <div className="banner" role="alert">
              <ErrorIcon />
              <span>{pageData.error}</span>
            </div>
          ) : null}

          <h1 className="heading">Enter your Aries Client ID</h1>

          <form onSubmit={handleSubmit} noValidate>
            <label className="label" htmlFor={INPUT_ID}>
              Client ID
            </label>
            <input
              className="input"
              id={INPUT_ID}
              name="client_id"
              type="text"
              value={clientId}
              onChange={(event) => {
                setClientId(event.target.value);
                if (fieldError) {
                  setFieldError(null);
                }
              }}
              placeholder="Enter your client ID"
              autoComplete="off"
              spellCheck={false}
              autoCapitalize="none"
              autoCorrect="off"
              autoFocus
              aria-invalid={fieldError ? true : undefined}
              aria-describedby={fieldError ? ERROR_ID : undefined}
            />
            {fieldError ? (
              <p className="field-error" id={ERROR_ID} role="alert">
                {fieldError}
              </p>
            ) : null}

            <button className="button" type="submit">
              Continue
            </button>
          </form>

          {pageData.clientCenterUrl ? (
            <p className="helper">
              Don&rsquo;t have a Client ID yet?{" "}
              <a
                href={pageData.clientCenterUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                Get one in the Client Center
              </a>
            </p>
          ) : null}
          {pageData.docsUrl ? (
            <p className="helper">
              <a
                href={pageData.docsUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                Read the setup docs
              </a>
            </p>
          ) : null}
        </div>
      </main>
    </div>
  );
}
