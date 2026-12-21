{
  description = "MandarinAssistant development shell (Maestro + adb)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    xcross.url = "github:arxdeus/xcross/v2.3.2";
    xcross.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { self, nixpkgs, xcross }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forEachSystem = f: nixpkgs.lib.genAttrs systems (system: f (import nixpkgs {
        inherit system;
        config = {
          allowUnfree = true;
          android_sdk.accept_license = true;
        };
      }));
    in
    {
      devShells = forEachSystem (pkgs:
        let
          androidComposition = pkgs.androidenv.composeAndroidPackages {
            cmdLineToolsVersion = "13.0";
            platformToolsVersion = "37.0.3";
            buildToolsVersions = [ "37.0.0" ];
            platformVersions = [ "37.0" ];
            abiVersions = [ "x86_64" ];
            includeEmulator = true;
            includeSystemImages = true;
            systemImageTypes = [ "google_apis_playstore" ];
          };
          androidSdk = "${androidComposition.androidsdk}/libexec/android-sdk";

          xcrossLatest = xcross.packages.${pkgs.stdenv.hostPlatform.system}.xcross.overrideAttrs {
            version = "2.3.2";
            src = pkgs.fetchurl {
              url = "https://github.com/arxdeus/xcross/releases/download/v2.3.2/xcross-linux-x64.tar.gz";
              hash = "sha256-0PIdAqEydfmTxJ39NK2wmA6+0cxgcZv0Y2PU9GiFFw8=";
            };
          };

          patchKonanLLVM = pkgs.writeShellScriptBin "patch-konan-llvm-nixos" ''
            set -euo pipefail

            loader="${pkgs.stdenv.cc.libc}/lib/ld-linux-x86-64.so.2"
            deps="''${KONAN_DATA_DIR:-$HOME/.konan}/cache/dependencies"

            if [ ! -d "$deps" ]; then
              exit 0
            fi

            find "$deps" -type f -path '*/bin/*' -print0 |
              while IFS= read -r -d "" binary; do
                interpreter=$(${pkgs.patchelf}/bin/patchelf --print-interpreter "$binary" 2>/dev/null || true)

                if [ "$interpreter" = "/lib64/ld-linux-x86-64.so.2" ]; then
                  ${pkgs.patchelf}/bin/patchelf --set-interpreter "$loader" "$binary"
                  echo "Patched $binary"
                fi
              done
          '';

          testsMaestro = pkgs.writeShellScriptBin "tests-maestro" ''
            set -euo pipefail

            root="$(git rev-parse --show-toplevel)"
            cd "$root"

            avd="Medium_Phone_API_37.0"
            sysimg="system-images;android-37;google_apis;x86_64"

            if ! avdmanager list avd -c | grep -qx "$avd"; then
              echo "tests-maestro: creating AVD $avd"
              echo "no" | avdmanager create avd \
                --name "$avd" \
                --package "$sysimg" \
                --device "medium_phone"
            fi

            running_emulator() {
              adb devices | awk '$2 == "device" && $1 ~ /^emulator-/ { print $1; exit }'
            }

            serial="$(running_emulator)"
            if [ -z "$serial" ]; then
              echo "tests-maestro: starting AVD $avd"
              nohup emulator -avd "$avd" >/dev/null 2>&1 &
              for _ in $(seq 1 60); do
                serial="$(running_emulator)"
                [ -n "$serial" ] && break
                sleep 2
              done
            fi
            if [ -z "$serial" ]; then
              echo "tests-maestro: no emulator came up (check 'adb devices' and the AVD)" >&2
              exit 1
            fi
            echo "tests-maestro: using emulator $serial"

            ./gradlew :androidApp:assembleDebug
            ANDROID_SERIAL="$serial" adb install -r androidApp/build/outputs/apk/debug/androidApp-debug.apk

            maestro --device="$serial" test \
              e2e/setup \
              e2e/dictionary \
              e2e/annotations \
              e2e/wordlists \
              e2e/widgets \
              e2e/config \
              e2e/misc
          '';
        in
        {
          default = xcross.lib.mkXcrossShell {
            inherit pkgs;
            flutter = pkgs.flutter;
            jdk = pkgs.temurin-bin-25;
            xcross = xcrossLatest;

            packages = [
              pkgs.maestro
              pkgs.temurin-bin-25
              patchKonanLLVM
              androidComposition.androidsdk
              # Static-site i18n generation (site/scripts/): YAML content files.
              pkgs.python3
              pkgs.python3Packages.pyyaml
              # Test suite for the site pipeline (site/tests/).
              pkgs.python3Packages.pytest
              testsMaestro
            ];

            shellHook = ''
              # Patch Kotlin/Native LLVM binaries on every direnv environment load.
              patch-konan-llvm-nixos

              # Gradle needs JDK 25 (Kotlin plugin) and JDK 21 (pinyin4kot/hsktextviews).
              export JAVA_HOME="${pkgs.temurin-bin-25.home}"
              project_root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
              mkdir -p "$project_root/.gradle/toolchains"
              ln -sfn "${pkgs.temurin-bin-25.home}" "$project_root/.gradle/toolchains/jdk25"
              # AGP's Maven aapt2 is a generic binary and cannot run on NixOS.
              ln -sfn "${androidSdk}/build-tools/37.0.0/aapt2" "$project_root/.gradle/aapt2"
              export ANDROID_HOME="${androidSdk}"
              export ANDROID_SDK_ROOT="${androidSdk}"
              export PATH="${androidSdk}/emulator:${androidSdk}/cmdline-tools/13.0/bin:${androidSdk}/platform-tools:$PATH"

              # Kotlin/Native prebuilt libs need libstdc++ on NixOS
              export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib pkgs.zlib ]}:''${LD_LIBRARY_PATH:-}"

              # Keep the site pre-commit hook installed (idempotent).
              if [ -f "$project_root/site/scripts/install-hooks.sh" ]; then
                (cd "$project_root" && site/scripts/install-hooks.sh) || true
              fi
            '';
          };
        }
      );
    };
}