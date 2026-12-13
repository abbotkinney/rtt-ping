package com.rttping

import android.Manifest
import android.app.Activity
import android.bluetooth.BluetoothAdapter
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
    private var devices: List<BluetoothDevice> = emptyList()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildUi()
        requestBluetoothPermissionIfNeeded()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(16, 16, 16, 16) }
        status = TextView(this).apply { text = "RF link: disconnected"; textSize = 16f }
        root.addView(status)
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
        root.addView(webView, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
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

    private fun openSdr() {
        val raw = webUrl.text.toString().trim()
        val uri = android.net.Uri.parse(raw)
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) { status.text = "Enter a valid HTTPS SDR URL"; return }
        webView.loadUrl(uri.toString())
    }

    override fun onDestroy() {
        try { socket?.close() } catch (_: Exception) {}
        webView.destroy()
        super.onDestroy()
    }
}
