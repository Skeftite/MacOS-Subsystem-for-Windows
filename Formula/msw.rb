class Msw < Formula
  desc "Run Windows programs and a Windows terminal on macOS, using Wine"
  homepage "https://github.com/Skeftite/MacOS-Subsystem-for-Windows"
  url "https://github.com/Skeftite/MacOS-Subsystem-for-Windows/archive/dfe9fb4317445b5b41160a0940f4c46b52d9a2a6.tar.gz"
  version "0.1.0"
  sha256 "0dd363c1404abcc90dcf774b28b36bf6d47705aed73f5beda7f783e3363abb8b"
  license "MIT"

  depends_on macos: :sonoma

  def install
    system "./app/build.sh"
    prefix.install "app/build/MSW.app"
    libexec.install "msw", "mswlib", "guest"
    (bin/"msw").write <<~SH
      #!/bin/sh
      export PYTHONDONTWRITEBYTECODE=1
      exec /usr/bin/python3 "#{opt_libexec}/msw" "$@"
    SH
  end

  def caveats
    <<~EOS
      Download the Windows engine once (it asks first):
        msw --setup

      Then open a Windows terminal in this window:
        msw

      Or open the app, which has terminal windows with tabs:
        open #{opt_prefix}/MSW.app

      Apple silicon Macs also need Rosetta:
        softwareupdate --install-rosetta
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/msw --version")
    system "/usr/bin/codesign", "--verify", prefix/"MSW.app"
  end
end
