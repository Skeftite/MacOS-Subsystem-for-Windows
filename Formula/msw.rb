class Msw < Formula
  desc "Run Windows programs and a Windows terminal on macOS, using Wine"
  homepage "https://github.com/Skeftite/MacOS-Subsystem-for-Windows"
  url "https://github.com/Skeftite/MacOS-Subsystem-for-Windows/archive/89c56b36bdf11bd7f23fc02bc2a55b6375d474c9.tar.gz"
  version "0.2.0"
  sha256 "dc110317c5b0deb7b8f8c284fa3b72c51094a42838b62898e951aa64e7952e85"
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
