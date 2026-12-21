package com.growthos.ai;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.URLUtil;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    private static final String PREFS = "growth_os_prefs";
    private static final String KEY_URL = "server_url";
    private WebView webView;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#070b14"));

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setBackgroundColor(Color.parseColor("#0a1020"));
        bar.setPadding(24, 16, 24, 16);
        bar.setGravity(Gravity.CENTER_VERTICAL);

        TextView title = new TextView(this);
        title.setText("GrowthOS AI");
        title.setTextColor(Color.parseColor("#38bdf8"));
        title.setTextSize(15f);
        bar.addView(title, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        Button urlBtn = new Button(this);
        urlBtn.setText("Server URL");
        urlBtn.setTextSize(11f);
        urlBtn.setTextColor(Color.WHITE);
        urlBtn.setBackgroundColor(Color.parseColor("#1e293b"));
        urlBtn.setOnClickListener(v -> promptForServerUrl(false));
        bar.addView(urlBtn);
        root.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#070b14"));
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, true);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    showOfflineMessage();
                }
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition, String mimeType, long contentLength) {
                try {
                    DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                    req.setMimeType(mimeType);
                    req.addRequestHeader("User-Agent", userAgent);
                    String filename = URLUtil.guessFileName(url, contentDisposition, mimeType);
                    req.setTitle(filename);
                    req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, filename);
                    DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                    if (dm != null) {
                        dm.enqueue(req);
                        Toast.makeText(MainActivity.this, "Downloading " + filename, Toast.LENGTH_SHORT).show();
                    }
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this, "Download failed: " + e.getMessage(), Toast.LENGTH_LONG).show();
                }
            }
        });

        root.addView(webView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(root);

        String savedUrl = prefs.getString(KEY_URL, "").trim();
        if (savedUrl.isEmpty()) {
            showSetupWelcome();
            promptForServerUrl(true);
        } else {
            webView.loadUrl(savedUrl);
        }
    }

    private void showSetupWelcome() {
        String html = "<html><body style='background:#070b14;color:#f1f5f9;font-family:sans-serif;padding:28px;text-align:center'>"
                + "<h2 style='color:#38bdf8'>GrowthOS AI</h2>"
                + "<p>Apna deployed Render FREE HTTPS URL enter karo aur pura 10-tab AI Growth OS phone app mein chalao.</p>"
                + "</body></html>";
        webView.loadDataWithBaseURL(null, html, "text/html", "UTF-8", null);
    }

    private void showOfflineMessage() {
        String saved = prefs.getString(KEY_URL, "");
        String html = "<html><body style='background:#070b14;color:#f1f5f9;font-family:sans-serif;padding:28px;text-align:center'>"
                + "<h3 style='color:#f59e0b'>Server waking up or unreachable</h3>"
                + "<p style='color:#94a3b8;font-size:13px'>" + saved + "</p>"
                + "<p>Render FREE server sleep mode se 30-50 second mein jaagta hai.</p>"
                + "<button onclick='location.reload()' style='background:#6366f1;color:#fff;border:0;padding:12px 20px;border-radius:10px;font-weight:bold'>Retry</button>"
                + "</body></html>";
        webView.loadDataWithBaseURL(saved, html, "text/html", "UTF-8", null);
    }

    private void promptForServerUrl(boolean firstRun) {
        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint("https://your-app.onrender.com");
        input.setText(prefs.getString(KEY_URL, ""));
        new AlertDialog.Builder(this)
                .setTitle(firstRun ? "Connect GrowthOS Server" : "Update Server URL")
                .setMessage("Apna Render FREE HTTPS URL paste karo:")
                .setView(input)
                .setPositiveButton("Connect", (dialog, which) -> {
                    String url = input.getText().toString().trim();
                    if (!url.startsWith("https://")) {
                        Toast.makeText(this, "Valid https:// URL required", Toast.LENGTH_LONG).show();
                        return;
                    }
                    prefs.edit().putString(KEY_URL, url).apply();
                    webView.loadUrl(url);
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
