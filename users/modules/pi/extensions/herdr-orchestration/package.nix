{
  runCommand,
  git,
  nodejs,
  pi-coding-agent,
  jq,
}:
runCommand "pi-herdr-orchestration"
  {
    nativeBuildInputs = [
      git
      nodejs
      pi-coding-agent
      jq
    ];
  }
  ''
    mkdir -p "$out" source
    cp ${./index.ts} "$out/index.ts"
    cp ${./core.mjs} "$out/core.mjs"
    ln -s "$out/core.mjs" source/core.mjs
    cp ${./core.test.mjs} source/core.test.mjs
    node --test source/core.test.mjs

    export HOME="$TMPDIR/home" PI_CODING_AGENT_DIR="$TMPDIR/pi"
    mkdir -p "$HOME" "$PI_CODING_AGENT_DIR/extensions"
    ln -s "$out" "$PI_CODING_AGENT_DIR/extensions/herdr-orchestration"
    printf '%s\n' '{"id":"test","type":"get_commands"}' \
      | pi --offline --no-session --no-approve --mode rpc > commands.json
    jq -e 'any(select(.id == "test").data.commands[]; .name == "orchestrate")' commands.json
  ''
