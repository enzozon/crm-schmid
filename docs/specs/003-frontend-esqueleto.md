# Spec 003 — Esqueleto do frontend

- **Status:** implementada
- **Issue:** #14
- **Tamanho (/maestro):** média
- **Autor / data:** orquestrador (Claude) + agy — 2026-11-27

## Objetivo
Base do frontend (React + Vite + TypeScript, pnpm) com o tema da Schmid e cliente tipado do backend.

## Contrato
- Consome `GET /health` do backend pelo proxy do Vite (`/api` → `http://localhost:8000`, prefixo removido).
- Tipos gerados de `backend/openapi.json` com `pnpm gen:api` (openapi-typescript) em `src/api/schema.d.ts`.

## Telas
- Inicial: título "CRM Schmid" e estado da API (carregando / ok / indisponível).

## Tema Schmid (tokens CSS em `src/styles/tokens.css`)
- Destaque amarelo `#FFE600` com texto `#111`; tinta `#1A1A19`; cinzas quentes `#F1F1EC #ECECE8 #D8D8D4 #B2B2AB #5D5D58 #3B3B38 #262624`; erro `#B3261E`; sucesso `#7FD69A`. Fonte Hanken Grotesk. Claro/escuro por `prefers-color-scheme`.

## Dados pessoais envolvidos
- Nenhum.

## Critérios de aceite
- **Dado** o backend no ar **quando** a tela inicial abre **então** mostra "API: ok".
- **Dado** o backend fora **quando** a tela abre **então** mostra "API indisponível".
- **Dado** um PR **quando** o CI roda **então** o job `frontend` passa (lint, typecheck, test).

## Fora do escopo
- E2E com Playwright (fica para quando houver fluxo real; o critério da issue foi adiado).
- Roteamento, autenticação, componentes de design system.
