"""Install the Android-only device plugin into the generated Tauri project."""
from pathlib import Path
import shutil


def configure(frontend):
    root = frontend / "src-tauri/gen/android/app"
    gradle = root / "build.gradle.kts"
    source = gradle.read_text(encoding="utf-8")
    if "com.journeyapps:zxing-android-embedded" not in source:
        source += '\ndependencies { implementation("com.journeyapps:zxing-android-embedded:4.3.0") }\n'
        gradle.write_text(source, encoding="utf-8")
    target = root / "src/main/java/app/ledgerly/companion"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(frontend / "src-tauri/LedgerDevice.kt", target / "LedgerDevice.kt")
    manifest = root / "src/main/AndroidManifest.xml"
    xml = manifest.read_text(encoding="utf-8")
    if "android.permission.CAMERA" not in xml:
        xml = xml.replace("<application", '<uses-permission android:name="android.permission.CAMERA"/>\n<application', 1)
    if "android.permission.USE_BIOMETRIC" not in xml:
        xml = xml.replace("<application", '<uses-permission android:name="android.permission.USE_BIOMETRIC"/>\n<application', 1)
    xml = xml.replace('android:allowBackup="true"', 'android:allowBackup="false"')
    manifest.write_text(xml, encoding="utf-8")


if __name__ == "__main__":
    configure(Path(__file__).resolve().parents[1] / "frontend")
