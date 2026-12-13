package com.rttping

import android.Manifest
import android.app.Activity
import android.bluetooth.BluetoothAdapter
import android.app.AlertDialog
import android.hardware.usb.UsbDevice
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothSocket
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebResourceRequest
import android.webkit.WebViewClient
import android.widget.*
import java.io.BufferedReader
import java.io.InputStreamReader
import java.util.UUID
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private val sppUuid = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
    private var socket: BluetoothSocket? = null
    private var reader: BufferedReader? = null
    private var writer: java.io.OutputStream? = null
    private lateinit var status: TextView
    private lateinit var devicePicker: Spinner
    private lateinit var sfInput: EditText
    private lateinit var webUrl: EditText
    private lateinit var webView: WebView
    private lateinit var gatewayUrl: EditText
    private lateinit var registryUrl: EditText
    private lateinit var registryTokenInput: EditText
    private lateinit var endpointPicker: Spinner
    private lateinit var agentTokenInput: EditText
    private lateinit var iqCaptureResult: TextView
    private var endpointIds: List<String> = emptyList()
    private var endpointUrls: List<String> = emptyList()
    private lateinit var sessionResult: TextView
    private lateinit var visibilityPicker: Spinner
    private lateinit var ttlInput: EditText
    private var devices: List<BluetoothDevice> = emptyList()
    private lateinit var usbRadioManager: UsbRadioManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        usbRadioManager = UsbRadioManager(this) { device, granted ->
            status.text = if (granted) "USB permission granted: ${device.productName ?: "USB device"}" else "USB permission denied: ${device.productName ?: "USB device"}"
        }
        buildUi()
        requestBluetoothPermissionIfNeeded()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(16, 16, 16, 16) }
        status = TextView(this).apply { text = "RF link: disconnected"; textSize = 16f }
        root.addView(status)
        root.addView(Button(this).apply { text = "Scan USB radios"; setOnClickListener { scanUsbRadios() } })
        devicePicker = Spinner(this)
        root.addView(devicePicker)
        val row = LinearLayout(this)
        row.addView(Button(this).apply { text = "Paired devices"; setOnClickListener { loadBondedDevices() } }, LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(Button(this).apply { text = "Connect SPP"; setOnClickListener { connectSelectedDevice() } }, LinearLayout.LayoutParams(0, -2, 1f))
        root.addView(row)
        sfInput = EditText(this).apply { hint = "Spreading factor (8–12)"; setText("8"); inputType = 2 }
        root.addView(sfInput)
        root.addView(Button(this).apply { text = "Send PING"; setOnClickListener { sendPing() } })
        webUrl = EditText(this).apply { hint = "SDR Web URL (https://...)"; isSingleLine = true }
        root.addView(webUrl)
        root.addView(Button(this).apply { text = "Open SDR"; setOnClickListener { openSdr() } })
        registryUrl = EditText(this).apply { hint = "SDR registry URL (https://...)"; isSingleLine = true }
        root.addView(registryUrl)
        registryTokenInput = EditText(this).apply {
            hint = "Registry access token"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
            isSingleLine = true
        }
        root.addView(registryTokenInput)
        root.addView(Button(this).apply { text = "Refresh SDR network"; setOnClickListener { refreshSdrNetwork() } })
        endpointPicker = Spinner(this)
        root.addView(endpointPicker)
        agentTokenInput = EditText(this).apply {
            hint = "Selected SDR agent token"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
            isSingleLine = true
        }
        root.addView(agentTokenInput)
        root.addView(Button(this).apply { text = "Send remote RF PING"; setOnClickListener { pingSelectedEndpoint() } })
        root.addView(Button(this).apply { text = "Capture 5-second IQ"; setOnClickListener { captureSelectedIq() } })
        iqCaptureResult = TextView(this).apply { text = "IQ captures will be saved in app-private storage."; setTextIsSelectable(true) }
        root.addView(iqCaptureResult)
        root.addView(Button(this).apply { text = "Inspect selected SDR"; setOnClickListener { inspectSelectedEndpoint() } })
        root.addView(Button(this).apply { text = "Open selected URL (if it has a web UI)"; setOnClickListener { openSelectedEndpoint() } })
        gatewayUrl = EditText(this).apply { hint = "Session gateway URL (HTTPS)"; isSingleLine = true }
        root.addView(gatewayUrl)
        visibilityPicker = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, listOf("public", "private"))
        }
        root.addView(visibilityPicker)
        ttlInput = EditText(this).apply { hint = "Session lifetime in seconds (60–86400)"; setText("900"); inputType = 2 }
        root.addView(ttlInput)
        root.addView(Button(this).apply { text = "Create temporary session"; setOnClickListener { createSession() } })
        sessionResult = TextView(this).apply { text = "Temporary share link will appear here."; setTextIsSelectable(true) }
        root.addView(sessionResult)
        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
            settings.javaScriptCanOpenWindowsAutomatically = false
            settings.setSupportMultipleWindows(false)
            settings.allowUniversalAccessFromFileURLs = false
            settings.allowFileAccessFromFileURLs = false
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    val target = request?.url ?: return true
                    if (target.scheme != "https") {
                        status.text = "Blocked non-HTTPS navigation"
                        return true
                    }
                    return false
                }
            }
            webChromeClient = WebChromeClient()
        }
        root.addView(webView, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, (320 * resources.displayMetrics.density).toInt()))
        val scroll = ScrollView(this)
        scroll.addView(root)
        setContentView(scroll)
    }

    private fun requestBluetoothPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= 31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED)
            requestPermissions(arrayOf(Manifest.permission.BLUETOOTH_CONNECT), 41)
    }

    private fun loadBondedDevices() {
        if (Build.VERSION.SDK_INT >= 31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
            requestBluetoothPermissionIfNeeded(); return
        }
        val adapter = BluetoothAdapter.getDefaultAdapter()
        if (adapter == null) { status.text = "Bluetooth is not available on this device"; return }
        devices = adapter.bondedDevices?.sortedBy { it.name ?: it.address }?.toList() ?: emptyList()
        devicePicker.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item,
            devices.map { "${it.name ?: "Bluetooth device"} — ${it.address}" })
        status.text = "Found ${devices.size} paired device(s). Pair the radio in Android Settings first."
    }

    private fun connectSelectedDevice() {
        if (devices.isEmpty()) { loadBondedDevices(); return }
        val device = devices.getOrNull(devicePicker.selectedItemPosition) ?: return
        status.text = "Connecting to ${device.name ?: device.address}…"
        thread {
            try {
                socket?.close()
                val s = device.createRfcommSocketToServiceRecord(sppUuid)
                s.connect()
                socket = s; reader = BufferedReader(InputStreamReader(s.inputStream)); writer = s.outputStream
                runOnUiThread { status.text = "SPP connected: ${device.name ?: device.address}" }
                while (s.isConnected) {
                    val line = reader?.readLine() ?: break
                    runOnUiThread { status.text = "RF response: $line" }
                }
            } catch (e: Exception) { runOnUiThread { status.text = "SPP error: ${e.message}" } }
        }
    }

    private fun sendPing() {
        val sf = sfInput.text.toString().toIntOrNull()
        if (sf == null || sf !in 8..12) { status.text = "Choose spreading factor 8 through 12"; return }
        val out = writer
        if (out == null || socket?.isConnected != true) { status.text = "Connect a paired SPP radio first"; return }
        try { out.write("PING $sf\n".toByteArray(Charsets.US_ASCII)); out.flush(); status.text = "PING SF$sf sent" }
        catch (e: Exception) { status.text = "Send failed: ${e.message}" }
    }

    private fun createSession() {
        val base = gatewayUrl.text.toString().trim().trimEnd('/')
        val uri = android.net.Uri.parse(base)
        val ttl = ttlInput.text.toString().toIntOrNull()
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) { status.text = "Enter a valid HTTPS session gateway URL"; return }
        if (ttl == null || ttl !in 60..86400) { status.text = "Session lifetime must be 60–86400 seconds"; return }
        val visibility = visibilityPicker.selectedItem?.toString() ?: "public"
        status.text = "Creating temporary session…"
        thread {
            try {
                val connection = (URL("$base/v1/sessions").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 10000
                    readTimeout = 10000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json")
                }
                connection.outputStream.use {
                    it.write(JSONObject().put("visibility", visibility).put("ttl_seconds", ttl).toString().toByteArray(Charsets.UTF_8))
                }
                val code = connection.responseCode
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                val body = stream?.bufferedReader()?.use { it.readText() } ?: "{}"
                connection.disconnect()
                if (code !in 200..299) throw IllegalStateException("Gateway returned HTTP $code: $body")
                val json = JSONObject(body)
                val view = json.optString("view_url").takeIf { it.isNotBlank() && it != "null" }
                val share = if (view == null) "Private session: no public viewer link." else if (view.startsWith("/")) "$base$view" else view
                val owner = json.getString("owner_token")
                runOnUiThread {
                    sessionResult.text = "Session expires at: ${json.getLong("expires_at")}\n$share\nOWNER TOKEN (keep private):\n$owner"
                    status.text = "Temporary $visibility session created"
                }
            } catch (e: Exception) {
                runOnUiThread { status.text = "Session creation failed: ${e.message}" }
            }
        }
    }

    private fun scanUsbRadios() {
        val usbDevices = usbRadioManager.devices()
        if (usbDevices.isEmpty()) {
            status.text = "No USB devices detected. Connect an SDR with a USB-OTG adapter."
            return
        }
        val labels = usbDevices.map { d ->
            "${d.productName ?: "USB device"} — VID ${d.vendorId.toString(16)} / PID ${d.productId.toString(16)}" +
                if (usbRadioManager.hasPermission(d)) " (permission granted)" else " (permission needed)"
        }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("USB devices")
            .setItems(labels) { _, which ->
                val device = usbDevices[which]
                if (usbRadioManager.hasPermission(device)) {
                    status.text = "USB permission already granted: ${device.productName ?: "USB device"}. RF driver is the next integration layer."
                } else {
                    usbRadioManager.requestPermission(device)
                    status.text = "Requesting Android USB permission for ${device.productName ?: "USB device"}…"
                }
            }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun refreshSdrNetwork() {
        val base = registryUrl.text.toString().trim().trimEnd('/')
        val uri = android.net.Uri.parse(base)
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) {
            status.text = "Enter a valid HTTPS registry URL"
            return
        }
        val registryToken = registryTokenInput.text.toString()
        if (registryToken.isBlank()) {
            status.text = "Enter the registry access token"
            return
        }
        status.text = "Loading remote SDR endpoints…"
        thread {
            try {
                val connection = (URL("$base/v1/endpoints").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 8000
                    readTimeout = 8000
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("Authorization", "Bearer $registryToken")
                }
                val code = connection.responseCode
                val body = (if (code in 200..299) connection.inputStream else connection.errorStream)
                    ?.bufferedReader()?.use { it.readText() } ?: "{}"
                connection.disconnect()
                if (code !in 200..299) throw IllegalStateException("Registry HTTP $code")
                val records = JSONObject(body).optJSONArray("endpoints") ?: org.json.JSONArray()
                val ids = mutableListOf<String>()
                val urls = mutableListOf<String>()
                val labels = mutableListOf<String>()
                for (i in 0 until records.length()) {
                    val item = records.getJSONObject(i)
                    val caps = item.optJSONObject("capabilities") ?: JSONObject()
                    val online = item.optBoolean("online", false)
                    val rx = caps.optBoolean("rx", false)
                    val tx = caps.optBoolean("tx", false) && caps.optBoolean("tx_authorized", false)
                    ids.add(item.optString("id"))
                    urls.add(item.optString("base_url"))
                    labels.add(item.optString("name") + " — " +
                        (if (online) "online" else "offline") +
                        " | RX:" + (if (rx) "yes" else "no") +
                        " TX:" + (if (tx) "authorized" else "no") +
                        " | " + item.optString("transport"))
                }
                runOnUiThread {
                    endpointIds = ids
                    endpointUrls = urls
                    endpointPicker.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, labels)
                    status.text = "Registry returned " + ids.size + " SDR endpoint(s)."
                }
            } catch (e: Exception) {
                runOnUiThread { status.text = "Registry connection failed: ${e.message}" }
            }
        }
    }

    private fun inspectSelectedEndpoint() {
        val base = endpointUrls.getOrNull(endpointPicker.selectedItemPosition)?.trim()?.trimEnd('/')
        val token = agentTokenInput.text.toString()
        val uri = android.net.Uri.parse(base ?: "")
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) {
            status.text = "Select a valid HTTPS SDR agent endpoint"
            return
        }
        if (token.isBlank()) {
            status.text = "Enter the selected site's SDR agent token"
            return
        }
        status.text = "Inspecting remote SDR capabilities and status…"
        thread {
            try {
                fun getJson(path: String): JSONObject {
                    val connection = (URL("$base$path").openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"
                        connectTimeout = 8000
                        readTimeout = 8000
                        setRequestProperty("Authorization", "Bearer $token")
                        setRequestProperty("Accept", "application/json")
                    }
                    val code = connection.responseCode
                    val body = (if (code in 200..299) connection.inputStream else connection.errorStream)
                        ?.bufferedReader()?.use { it.readText() } ?: "{}"
                    connection.disconnect()
                    if (code !in 200..299) throw IllegalStateException("HTTP $code: $body")
                    return JSONObject(body)
                }
                val caps = getJson("/v1/radio/capabilities")
                val site = getJson("/v1/radio/status")
                runOnUiThread {
                    status.text = "SDR site inspected"
                    iqCaptureResult.text = "CAPABILITIES\n$caps\n\nSITE STATUS\n$site"
                }
            } catch (e: Exception) {
                runOnUiThread { status.text = "SDR inspection failed: ${e.message}" }
            }
        }
    }

    private fun captureSelectedIq() {
        val index = endpointPicker.selectedItemPosition
        val base = endpointUrls.getOrNull(index)?.trim()?.trimEnd('/')
        val token = agentTokenInput.text.toString()
        val uri = android.net.Uri.parse(base ?: "")
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) {
            status.text = "Select a valid HTTPS SDR agent endpoint"
            return
        }
        if (token.isBlank()) {
            status.text = "Enter the selected site's SDR agent token"
            return
        }
        status.text = "Requesting bounded receive-only IQ capture…"
        thread {
            try {
                val create = (URL("$base/v1/radio/iq/sessions").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 10000
                    readTimeout = 10000
                    doOutput = true
                    setRequestProperty("Authorization", "Bearer $token")
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("Accept", "application/json")
                }
                create.outputStream.use {
                    it.write(JSONObject().put("duration_s", 5.0).toString().toByteArray(Charsets.UTF_8))
                }
                val createCode = create.responseCode
                val createBody = (if (createCode in 200..299) create.inputStream else create.errorStream)
                    ?.bufferedReader()?.use { it.readText() } ?: "{}"
                create.disconnect()
                if (createCode !in 200..299) throw IllegalStateException("IQ session HTTP $createCode: $createBody")
                val session = JSONObject(createBody)
                val sessionId = session.getString("id")
                val stream = (URL("$base/v1/radio/iq/sessions/$sessionId/stream").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 10000
                    readTimeout = 40000
                    setRequestProperty("Authorization", "Bearer $token")
                    setRequestProperty("Accept", "application/octet-stream")
                }
                val streamCode = stream.responseCode
                if (streamCode !in 200..299) {
                    val error = stream.errorStream?.bufferedReader()?.use { it.readText() } ?: "no response body"
                    stream.disconnect()
                    throw IllegalStateException("IQ stream HTTP $streamCode: $error")
                }
                val file = java.io.File(cacheDir, "rttping_iq_$sessionId.cu8")
                var total = 0L
                var sampleCount = 0L
                var sumI = 0.0
                var sumQ = 0.0
                var sumPower = 0.0
                stream.inputStream.use { input ->
                    file.outputStream().use { output ->
                        val buffer = ByteArray(32768)
                        while (true) {
                            val n = input.read(buffer)
                            if (n < 0) break
                            total += n
                            var offset = 0
                            while (offset + 1 < n) {
                                val iv = (buffer[offset].toInt() and 0xff) - 127.5
                                val qv = (buffer[offset + 1].toInt() and 0xff) - 127.5
                                sumI += iv
                                sumQ += qv
                                sumPower += iv * iv + qv * qv
                                sampleCount++
                                offset += 2
                            }
                            if (total > 64L * 1024L * 1024L) throw IllegalStateException("IQ response exceeded client safety limit")
                            output.write(buffer, 0, n)
                        }
                    }
                }
                val sampleRate = stream.getHeaderField("X-IQ-Sample-Rate") ?: session.optString("sample_rate_hz")
                val frequency = stream.getHeaderField("X-IQ-Center-Frequency-Hz") ?: session.optString("center_frequency_hz")
                stream.disconnect()
                val statusConnection = (URL("$base/v1/radio/iq/sessions/$sessionId").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 5000
                    readTimeout = 5000
                    setRequestProperty("Authorization", "Bearer $token")
                }
                val finalSession = JSONObject(statusConnection.inputStream.bufferedReader().use { it.readText() })
                statusConnection.disconnect()
                if (finalSession.optString("state") == "error") {
                    throw IllegalStateException("SDR IQ stream error: " + finalSession.optString("error"))
                }
                val dcI = if (sampleCount > 0) sumI / sampleCount else 0.0
                val dcQ = if (sampleCount > 0) sumQ / sampleCount else 0.0
                val rms = if (sampleCount > 0) kotlin.math.sqrt(sumPower / (2.0 * sampleCount)) else 0.0
                val captureSeconds = if ((sampleRate.toDoubleOrNull() ?: 0.0) > 0.0)
                    sampleCount / sampleRate.toDouble() else 0.0
                runOnUiThread {
                    iqCaptureResult.text = "Captured $total bytes / $sampleCount complex samples of RTL-SDR CU8 IQ\n" +
                        "Center: $frequency Hz | Sample rate: $sampleRate samples/s\n" +
                        "Duration: ${"%.3f".format(captureSeconds)} s | DC I/Q: ${"%.2f".format(dcI)} / ${"%.2f".format(dcQ)} | RMS: ${"%.2f".format(rms)}\n" +
                        "State: ${finalSession.optString("state")}\nSaved: ${file.absolutePath}"
                    status.text = "IQ capture complete"
                }
            } catch (e: Exception) {
                runOnUiThread { status.text = "IQ capture failed: ${e.message}" }
            }
        }
    }

    private fun pingSelectedEndpoint() {
        val index = endpointPicker.selectedItemPosition
        val base = endpointUrls.getOrNull(index)?.trim()?.trimEnd('/')
        val token = agentTokenInput.text.toString()
        val sf = sfInput.text.toString().toIntOrNull()
        val uri = android.net.Uri.parse(base ?: "")
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) {
            status.text = "Select a valid HTTPS SDR agent endpoint"
            return
        }
        if (token.isBlank()) {
            status.text = "Enter the selected site's SDR agent token"
            return
        }
        if (sf == null || sf !in 8..12) {
            status.text = "Choose spreading factor 8 through 12"
            return
        }
        status.text = "Sending authenticated remote RF PING…"
        thread {
            try {
                val connection = (URL("$base/v1/radio/tests/ping").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 10000
                    readTimeout = 40000
                    doOutput = true
                    setRequestProperty("Authorization", "Bearer $token")
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("Accept", "application/json")
                }
                connection.outputStream.use {
                    it.write(JSONObject().put("sf", sf).put("timeout_s", 6.0).toString().toByteArray(Charsets.UTF_8))
                }
                val code = connection.responseCode
                val response = (if (code in 200..299) connection.inputStream else connection.errorStream)
                    ?.bufferedReader()?.use { it.readText() } ?: "{}"
                connection.disconnect()
                if (code !in 200..299) throw IllegalStateException("SDR agent HTTP $code: $response")
                val result = JSONObject(response).optJSONObject("rf_result") ?: JSONObject(response)
                runOnUiThread {
                    status.text = "Remote RF result: " + result.toString()
                }
            } catch (e: Exception) {
                runOnUiThread { status.text = "Remote RF PING failed: ${e.message}" }
            }
        }
    }

    private fun openSelectedEndpoint() {
        val index = endpointPicker.selectedItemPosition
        val target = endpointUrls.getOrNull(index)
        val uri = android.net.Uri.parse(target ?: "")
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) {
            status.text = "Selected endpoint has no valid HTTPS site URL"
            return
        }
        webView.loadUrl(uri.toString())
        status.text = "Opened selected SDR site. Registry discovery does not itself provide IQ streaming or radio control."
    }

    private fun openSdr() {
        val raw = webUrl.text.toString().trim()
        val uri = android.net.Uri.parse(raw)
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) { status.text = "Enter a valid HTTPS SDR URL"; return }
        webView.loadUrl(uri.toString())
    }

    override fun onDestroy() {
        try { socket?.close() } catch (_: Exception) {}
        webView.destroy()
        usbRadioManager.close()
        super.onDestroy()
    }
}
