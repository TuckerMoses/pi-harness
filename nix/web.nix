# pi-web-access for the Researcher, with a fixed configuration and two narrow tools.
# `loopback` exists for the test fixture only. No Home Manager option sets it.
{ pkgs, extensions, provider, loopback ? [] }:
let
  config = pkgs.writeText "web-search.json" (builtins.toJSON ({
    # One named provider. The package falls back only from "auto" or a list.
    inherit provider;
    webSearch.allowedProviders = [ provider ];
    retrievalOnly = provider != "openai"; # OpenAI's search is itself a model call.
    openaiSearchProviders = [ "openai" ];
    openaiSearchModel = "gpt-6-luna";
    workflow = "none";
    toolActivation = "eager";
    tools = { sourceCheck.enabled = false; getSearchContent.enabled = false; };
    # Pages come straight from the site: no reader service, clone, video model or cookies.
    fetch = { allowedModes = [ "readable" ]; defaultMode = "readable"; };
    fetchRouting = { providers = [ "http" ]; allowRemoteHostedProviders = false; };
    fetchContent.userAgent = "pi-web-access/0.49.0";
    githubClone.enabled = false;
    githubPrIssue.enabled = false;
    youtube.enabled = false;
    image.enabled = false;
    allowBrowserCookies = false;
    pdf = { provider = "unpdf"; maxSizeMB = 20; };
    maxInlineContentChars = 30000;
  } // pkgs.lib.optionalAttrs (loopback != []) { ssrf.allowRanges = loopback; }));
in pkgs.runCommand "pi-web-research" { passthru = { inherit provider config; }; } ''
  mkdir "$out"
  cp -r ${extensions.web}/{package.json,LICENSE,dist} "$out/"
  chmod -R u+w "$out"
  ln -s ${extensions.web}/node_modules "$out/node_modules"
  cp ${../extensions/web.ts} "$out/index.ts"
  # Read this configuration only, never a writable one in the Pi home. The package checks
  # a name's addresses and then resolves it again to connect, so check at connection too.
  substituteInPlace "$out/dist/index.js" \
    --replace-fail 'return join(getWebSearchConfigDir(), "web-search.json");' 'return "${config}";' \
    --replace-fail 'const fetchImpl = options.fetch ?? fetch;' '
    const undici = await import("undici");
    const lookup = (host, { all }, done) => defaultLookup(host).then((found) => {
      for (const { address } of found) assertPublicAddress(address, host, parseAllowRanges(options.allowRanges));
      return found;
    }).then((found) => all ? done(null, found) : done(null, found[0].address, found[0].family), done);
    const dispatcher = new undici.Agent({ allowH2: false, pipelining: 0, connect: { lookup } });
    const fetchImpl = options.fetch ?? ((target, request) => undici.fetch(target, { ...request, dispatcher }));'
''
