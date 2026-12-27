class Msw < Formula
  desc "Run Windows programs and a Windows terminal on macOS, using Wine"
  homepage "https://github.com/Skeftite/MacOS-Subsystem-for-Windows"
  url "https://github.com/Skeftite/MacOS-Subsystem-for-Windows/archive/aa25b337cc9cd511a6a70243a611c787fdb89270.tar.gz"
  version "0.3.0"
  sha256 "1208c152c45f54c88f6b49b8549b14b6f8ed3fec645ff533fbaf05dc69bbdb6a"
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
