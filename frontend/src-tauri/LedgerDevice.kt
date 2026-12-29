package app.ledgerly.companion

import android.app.Activity
import android.hardware.biometrics.BiometricManager.Authenticators
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.view.View
import android.view.WindowInsets
import android.webkit.WebView
import androidx.activity.OnBackPressedCallback
import androidx.activity.ComponentActivity
import androidx.activity.result.ActivityResult
import app.tauri.annotation.ActivityCallback
import app.tauri.annotation.Command
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import com.journeyapps.barcodescanner.ScanOptions
import java.security.KeyStore
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

@TauriPlugin
class LedgerDevice(private val activity: Activity) : Plugin(activity) {
    private val alias = "ledgerly-companion-v1"

    override fun load(webView: WebView) {
        webView.post {
            if (Build.VERSION.SDK_INT >= 30) {
                activity.window.setDecorFitsSystemWindows(false)
                val content = activity.findViewById<View>(android.R.id.content)
                content.setOnApplyWindowInsetsListener { view, insets ->
                    val edges = insets.getInsets(WindowInsets.Type.systemBars() or
                        WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                    view.setPadding(edges.left, edges.top, edges.right, edges.bottom)
                    WindowInsets.CONSUMED
                }
                content.requestApplyInsets()
            }
            val owner = activity as ComponentActivity
            owner.onBackPressedDispatcher.addCallback(owner, object : OnBackPressedCallback(true) {
                override fun handleOnBackPressed() {
                    webView.evaluateJavascript(
                        "window.dispatchEvent(new Event('ledgerly-back',{cancelable:true}))"
                    ) { unhandled ->
                        if (unhandled == "true") owner.moveTaskToBack(true)
                    }
                }
            })
        }
    }

    @Command
    fun scan(invoke: Invoke) {
        val options = ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            .setPrompt("Scan your Ledgerly desktop QR").setBeepEnabled(false)
            .setOrientationLocked(false)
        startActivityForResult(invoke, options.createScanIntent(activity), "scanResult")
    }

    @ActivityCallback
    fun scanResult(invoke: Invoke, result: ActivityResult) {
        val text = result.data?.getStringExtra("SCAN_RESULT")
        if (result.resultCode != Activity.RESULT_OK || text == null) {
            invoke.reject("Scan cancelled")
            return
        }
        invoke.resolve(JSObject().apply { put("value", text) })
    }

    @Command
    fun unlock(invoke: Invoke) {
        if (Build.VERSION.SDK_INT < 30) {
            invoke.reject("Android 11 required")
            return
        }
        activity.runOnUiThread {
            try {
                val prefs = activity.getSharedPreferences(alias, Activity.MODE_PRIVATE)
                val sealed = prefs.getString("wrapped", null)?.let { Base64.decode(it, Base64.NO_WRAP) }
                val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
                val key = store.getKey(alias, null) as? SecretKey ?: run {
                    require(sealed == null)
                    val purposes = KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
                    val spec = KeyGenParameterSpec.Builder(alias, purposes)
                        .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                        .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                        .setUserAuthenticationRequired(true)
                        .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG or KeyProperties.AUTH_DEVICE_CREDENTIAL)
                        .build()
                    KeyGenerator.getInstance("AES", "AndroidKeyStore").apply { init(spec) }.generateKey()
                }
                val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                if (sealed == null) cipher.init(Cipher.ENCRYPT_MODE, key)
                else cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, sealed, 0, 12))
                val prompt = BiometricPrompt.Builder(activity)
                    .setTitle("Unlock Ledgerly")
                    .setAllowedAuthenticators(Authenticators.BIOMETRIC_STRONG or Authenticators.DEVICE_CREDENTIAL)
                    .build()
                prompt.authenticate(BiometricPrompt.CryptoObject(cipher), CancellationSignal(),
                    activity.mainExecutor, object : BiometricPrompt.AuthenticationCallback() {
                        override fun onAuthenticationError(code: Int, message: CharSequence) {
                            invoke.reject("Authentication cancelled")
                        }
                        override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                            try {
                                val unlocked = requireNotNull(result.cryptoObject?.cipher)
                                val secret = if (sealed != null) unlocked.doFinal(sealed, 12, sealed.size - 12)
                                else {
                                    val generated = ByteArray(32).also { SecureRandom().nextBytes(it) }
                                    val wrapped = unlocked.iv + unlocked.doFinal(generated)
                                    check(prefs.edit().putString("wrapped", Base64.encodeToString(wrapped, Base64.NO_WRAP)).commit())
                                    generated
                                }
                                invoke.resolve(JSObject().apply { put("value", Base64.encodeToString(secret, Base64.NO_WRAP)) })
                                secret.fill(0)
                            } catch (e: Exception) { invoke.reject("Device key unavailable") }
                        }
                    })
            } catch (e: Exception) { invoke.reject("Set up a secure device lock") }
        }
    }
}
