# Vionexa AI

A browser-first interface for an AI-powered text-to-video creation studio. The current experience is a static, dependency-free frontend with an interactive concept preview; it does not render video yet.

## Run locally

Open `index.html` in a modern browser, or serve this directory with any static web server. For example:

```sh
python3 -m http.server 8000
```

Then visit <http://localhost:8000>.

## Current scope

- Responsive studio layout for desktop and mobile browsers.
- Prompt editor with character count, example ideas, and clear action.
- Aspect-ratio and clip-length controls reflected in the concept preview.
- Accessible labels, keyboard focus states, and reduced-motion support.
- No build step or external JavaScript dependencies.

The preview is intentionally a prompt visualization, not a generated video. Connect a video-generation API to enable rendering.
