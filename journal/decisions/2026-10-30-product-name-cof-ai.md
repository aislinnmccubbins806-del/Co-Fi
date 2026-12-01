# Product name: Cof-Ai

Date: 2026-10-30

## Goal

Choose a clear, friendly name for the local developer companion.

## Decision

Use **Cof-Ai** as the product name, with “local developer companion” as the description.

## Why

The user suggested “Cof-Ai” because it is cute and hints at its purpose. The product remains a local aid for project context and next steps, not an autonomous coding agent.

## What changed

Updated the app title, desktop UI heading, package metadata, schema IDs, app-data folder name, README, product notes, and source specification.

## Checks

The five-test CLI suite passed twice after the rename. The renamed editable package installed locally, `companion --help` worked, and provider discovery still returned paths without running those providers.

