# Vionexa AI

A small text-to-video studio powered by Runway's Gen-4.5 API.

## Run locally

Requirements: Node.js 20 or newer and a Runway API secret with video-generation access.

```sh
export RUNWAYML_API_SECRET="your-runway-api-secret"
npm start
```

Open [http://localhost:3000](http://localhost:3000). Keep the API secret in your environment; never put it in browser code or commit it to Git.

Each submitted generation uses Runway credits. Generated video links expire, so download videos you want to keep.

This is a local MVP, not a public multi-user service. Before exposing it to the internet, add authentication and rate limits so other people cannot spend your Runway credits.

Run the server tests with:

```sh
npm test
```

The app uses Node's built-in HTTP server and fetch, so it has no runtime dependencies.
