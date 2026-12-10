# Puerto 8080 en público: por qué se cae y cómo dejarlo automático

El hub llega al API por `https://pisa-hana-real-j47x6vv94rr2prg-8080.app.github.dev`.
Ese puerto **vuelve a `private` cada vez que el Codespace arranca**, y en `private`
GitHub pide iniciar sesión antes de llegar al API. GitHub lo documenta así:
"A public forwarded port will automatically revert back to private ... if you restart
the codespace" (docs.github.com, *Security in GitHub Codespaces*).

Medido aquí: dos ciclos de apagado/encendido, el puerto apareció en `private` desde el
primer segundo en ambos. También probamos `portsAttributes` con `"visibility": "public"`
en `.devcontainer/devcontainer.json`: la etiqueta sí se aplica (el puerto sale como
"API consola PISA", lo que prueba que el archivo se relee en cada arranque), pero la
visibilidad se ignora; esa propiedad sigue siendo una propuesta abierta de la
especificación de devcontainers.

## Lo que ya está puesto

`demo/bootstrap.sh`, al final del arranque, intenta reponer el puerto en público:

```
TOK_PUERTO="${CODESPACES_PORTS_TOKEN:-${GITHUB_TOKEN:-}}"
if [ -n "$TOK_PUERTO" ] && command -v gh >/dev/null 2>&1; then
  export GH_TOKEN=$TOK_PUERTO
  for i in 1 2 3 4 5 6; do
    gh codespace ports visibility 8080:public -c "$CS_NAME" && break
    sleep 10
  done
fi
```

Hoy no hay token dentro del contenedor (la variable `GITHUB_TOKEN` no existe en el
entorno del arranque y `GITHUB_CODESPACE_TOKEN` devuelve 401 contra la API de
Codespaces), así que ese paso solo deja el aviso en la bitácora y sigue. Para que
funcione hace falta un secreto.

## El secreto que falta (lo autoriza el usuario, no se crea solo)

- **Nombre**: `CODESPACES_PORTS_TOKEN`
- **Qué es**: un token de GitHub de la cuenta dueña del Codespace con permiso para
  administrar Codespaces. Sirven dos formas:
  - Token clásico con el alcance `codespace` (es el mínimo; `repo` no hace falta).
  - Token fine-grained con el permiso de cuenta **Codespaces: Read and write**.
- **Dónde se guarda**: como secreto de Codespaces de la cuenta (no del repositorio),
  en <https://github.com/settings/codespaces> → *New secret* → nombre
  `CODESPACES_PORTS_TOKEN`, valor el token, y acceso al repositorio
  `sim-formateo/hana-backint-poc-gcp`. También se puede crear con
  `gh secret set CODESPACES_PORTS_TOKEN --app codespaces --repos sim-formateo/hana-backint-poc-gcp`.
- **Qué pasa al ponerlo**: en el siguiente arranque, el bootstrap abre el puerto solo y
  la consola del hub deja de necesitar el comando manual. No hay que tocar nada más.

## Mientras no exista el secreto

Una vez por arranque, desde una terminal con GitHub CLI:

```
gh codespace ports visibility 8080:public -c pisa-hana-real-j47x6vv94rr2prg
```

La consola lo dice con esas palabras cuando el puerto está cerrado: muestra
"No se pudo hablar con el API del ambiente", el motivo (puerto en `private`,
API sin responder, o página en vez de datos) y ese mismo comando.
