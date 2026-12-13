package com.rttping

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build

/**
 * USB host discovery and Android permission broker.
 *
 * This deliberately does not claim to stream IQ or transmit. Device-specific
 * RTL-SDR/HackRF drivers are a separate backend that will consume the granted
 * UsbDeviceConnection in a later integration step.
 */
class UsbRadioManager(
    private val context: Context,
    private val onPermissionResult: (UsbDevice, Boolean) -> Unit
) {
    companion object {
        private const val ACTION_USB_PERMISSION = "com.rttping.action.USB_PERMISSION"
    }

    private val manager = context.getSystemService(Context.USB_SERVICE) as UsbManager
    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action != ACTION_USB_PERMISSION) return
            val device = if (Build.VERSION.SDK_INT >= 33) {
                intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)
            } ?: return
            onPermissionResult(device, intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false))
        }
    }

    init {
        val filter = IntentFilter(ACTION_USB_PERMISSION)
        if (Build.VERSION.SDK_INT >= 33) {
            context.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            context.registerReceiver(receiver, filter)
        }
    }

    fun devices(): List<UsbDevice> = manager.deviceList.values.sortedWith(
        compareBy<UsbDevice>({ it.vendorId }, { it.productId }, { it.deviceName })
    )

    fun hasPermission(device: UsbDevice): Boolean = manager.hasPermission(device)

    fun requestPermission(device: UsbDevice) {
        val intent = Intent(ACTION_USB_PERMISSION).setPackage(context.packageName)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
        val permissionIntent = PendingIntent.getBroadcast(context, device.deviceId, intent, flags)
        manager.requestPermission(device, permissionIntent)
    }

    fun close() {
        try { context.unregisterReceiver(receiver) } catch (_: IllegalArgumentException) { }
    }
}
