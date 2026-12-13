package com.cartz.studio;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.widget.Button;
import android.widget.TextView;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;

public class MainActivity extends Activity {
    private static final int REQ_PICK_ROM = 101;
    private static final int REQ_PICK_CARTZ = 102;
    private static final int REQ_SAVE_FILE = 103;

    private TextView txtOutput;
    private byte[] pendingBytes;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        txtOutput = findViewById(R.id.txtOutput);
        Button btnEncode = findViewById(R.id.btnEncode);
        Button btnDecode = findViewById(R.id.btnDecode);

        btnEncode.setOnClickListener(v -> openPicker(REQ_PICK_ROM));
        btnDecode.setOnClickListener(v -> openPicker(REQ_PICK_CARTZ));
    }

    private void openPicker(int code) {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        startActivityForResult(i, code);
    }

    private void saveDocument(String suggestedName) {
        Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("application/octet-stream");
        i.putExtra(Intent.EXTRA_TITLE, suggestedName);
        startActivityForResult(i, REQ_SAVE_FILE);
    }

    private String queryName(Uri uri) {
        try (Cursor c = getContentResolver().query(uri, null, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) return c.getString(idx);
            }
        } catch (Exception ignored) {}
        return "rom.bin";
    }

    private byte[] readAll(Uri uri) throws Exception {
        try (InputStream in = getContentResolver().openInputStream(uri);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
            return out.toByteArray();
        }
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        if (res != RESULT_OK || data == null || data.getData() == null) return;
        Uri uri = data.getData();

        if (req == REQ_SAVE_FILE) {
            if (pendingBytes == null) return;
            try (OutputStream os = getContentResolver().openOutputStream(uri)) {
                os.write(pendingBytes);
                txtOutput.append("\n\nSaved successfully.");
            } catch (Exception e) {
                txtOutput.append("\n\nSave error: " + e.getMessage());
            } finally {
                pendingBytes = null;
            }
            return;
        }

        txtOutput.setText("Processing in native C++...");
        new Thread(() -> {
            try {
                byte[] input = readAll(uri);
                String name = queryName(uri);
                Object[] result = (req == REQ_PICK_ROM)
                        ? NativeCodec.packRom(input, name)
                        : NativeCodec.unpackCartz(input);
                byte[] outData = (byte[]) result[0];
                String outName = (String) result[1];
                String summary = (String) result[2];
                runOnUiThread(() -> {
                    txtOutput.setText(summary);
                    if (outData != null && outName != null) {
                        pendingBytes = outData;
                        saveDocument(outName);
                    }
                });
            } catch (Exception e) {
                runOnUiThread(() -> txtOutput.setText("Error: " + e.getMessage()));
            }
        }).start();
    }
}
