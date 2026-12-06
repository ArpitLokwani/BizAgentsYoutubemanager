package com.bizagents.mobile;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

public class MainActivity extends Activity {
    private static final String PREFS = "bizagents_mobile";
    private static final String SERVER_KEY = "server_url";
    private static final int ORANGE = Color.rgb(244, 119, 33);
    private LinearLayout root;
    private WebView webView;
    private String serverUrl;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.rgb(255, 247, 241));
        getWindow().setNavigationBarColor(Color.WHITE);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        serverUrl = getPreferences(MODE_PRIVATE).getString(SERVER_KEY, "");
        buildShell();
        if (serverUrl.isEmpty()) showConnectScreen(""); else showApp();
    }

    private void buildShell() {
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.rgb(248, 249, 251));

        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(18), dp(10), dp(14), dp(10));
        bar.setBackgroundColor(Color.WHITE);
        TextView brand = text("BizAgents", 18, Color.rgb(36, 36, 36), true);
        bar.addView(brand, new LinearLayout.LayoutParams(0, dp(42), 1));
        Button change = new Button(this);
        change.setText("Server");
        change.setTextColor(ORANGE);
        change.setTextSize(13);
        change.setAllCaps(false);
        change.setBackgroundColor(Color.TRANSPARENT);
        change.setOnClickListener(v -> showConnectScreen(""));
        bar.addView(change);
        root.addView(bar, new LinearLayout.LayoutParams(-1, dp(60)));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.rgb(248, 249, 251));
        webView.getSettings().setJavaScriptEnabled(true);
        webView.getSettings().setDomStorageEnabled(true);
        webView.getSettings().setAllowFileAccess(false);
        webView.setWebChromeClient(new WebChromeClient());
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase();
                Uri base = Uri.parse(serverUrl);
                if (host.equalsIgnoreCase(base.getHost())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (Exception ignored) { }
                return true;
            }
        });
        root.addView(webView, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
    }

    private void showConnectScreen(String message) {
        if (webView != null) webView.setVisibility(View.GONE);
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(24), dp(26), dp(24), dp(24));
        card.setBackground(rounded(Color.WHITE, dp(18)));
        card.setElevation(dp(3));

        TextView kicker = text("MOBILE CREATOR STUDIO", 11, ORANGE, true);
        card.addView(kicker);
        TextView title = text("Connect to your backend", 23, Color.rgb(36, 36, 36), true);
        LinearLayout.LayoutParams titleParams = new LinearLayout.LayoutParams(-1, -2);
        titleParams.topMargin = dp(12);
        card.addView(title, titleParams);
        TextView help = text("Enter the address of the computer or server running BizAgents. Your phone and computer should be on the same Wi-Fi network.", 14, Color.rgb(105, 105, 105), false);
        help.setLineSpacing(dp(3), 1f);
        LinearLayout.LayoutParams helpParams = new LinearLayout.LayoutParams(-1, -2);
        helpParams.topMargin = dp(10);
        card.addView(help, helpParams);

        EditText address = new EditText(this);
        address.setSingleLine(true);
        address.setTextSize(15);
        address.setHint("http://192.168.1.20:8001");
        address.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        address.setImeOptions(EditorInfo.IME_ACTION_GO);
        address.setPadding(dp(13), dp(12), dp(13), dp(12));
        address.setBackground(rounded(Color.rgb(250, 250, 250), dp(9), Color.rgb(226, 226, 226)));
        if (!serverUrl.isEmpty()) address.setText(serverUrl);
        LinearLayout.LayoutParams inputParams = new LinearLayout.LayoutParams(-1, dp(52));
        inputParams.topMargin = dp(22);
        card.addView(address, inputParams);

        TextView error = text(message, 12, Color.rgb(200, 60, 60), false);
        LinearLayout.LayoutParams errorParams = new LinearLayout.LayoutParams(-1, -2);
        errorParams.topMargin = dp(8);
        card.addView(error, errorParams);

        Button connect = new Button(this);
        connect.setText("Open BizAgents");
        connect.setAllCaps(false);
        connect.setTextColor(Color.WHITE);
        connect.setTextSize(15);
        connect.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        connect.setBackground(rounded(ORANGE, dp(10)));
        LinearLayout.LayoutParams buttonParams = new LinearLayout.LayoutParams(-1, dp(50));
        buttonParams.topMargin = dp(16);
        card.addView(connect, buttonParams);

        TextView tip = text("On your computer, start the server with:  uvicorn backend.main:app --host 0.0.0.0 --port 8001", 12, Color.rgb(125, 125, 125), false);
        tip.setLineSpacing(dp(3), 1f);
        LinearLayout.LayoutParams tipParams = new LinearLayout.LayoutParams(-1, -2);
        tipParams.topMargin = dp(20);
        card.addView(tip, tipParams);

        connect.setOnClickListener(v -> connectTo(address.getText().toString()));
        address.setOnEditorActionListener((v, action, event) -> {
            if (action == EditorInfo.IME_ACTION_GO) { connectTo(address.getText().toString()); return true; }
            return false;
        });

        LinearLayout page = new LinearLayout(this);
        page.setGravity(Gravity.CENTER);
        page.setPadding(dp(20), dp(24), dp(20), dp(24));
        page.addView(card, new LinearLayout.LayoutParams(-1, -2));
        int old = root.indexOfChild(webView);
        if (old >= 0) root.removeViewAt(old);
        if (root.getChildCount() > 1) root.removeViewAt(1);
        root.addView(page, new LinearLayout.LayoutParams(-1, 0, 1));
    }

    private void connectTo(String value) {
        String candidate = value.trim().replaceAll("/+$", "");
        Uri uri = Uri.parse(candidate);
        if (!("http".equalsIgnoreCase(uri.getScheme()) || "https".equalsIgnoreCase(uri.getScheme())) || uri.getHost() == null) {
            showConnectScreen("Enter a valid address, for example http://192.168.1.20:8001");
            return;
        }
        serverUrl = candidate;
        getPreferences(MODE_PRIVATE).edit().putString(SERVER_KEY, serverUrl).apply();
        showApp();
    }

    private void showApp() {
        if (root.getChildCount() > 1) root.removeViewAt(1);
        if (webView.getParent() != root) root.addView(webView, new LinearLayout.LayoutParams(-1, 0, 1));
        webView.setVisibility(View.VISIBLE);
        webView.loadUrl(serverUrl + "/");
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.getVisibility() == View.VISIBLE && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    private GradientDrawable rounded(int color, int radius) { return rounded(color, radius, color); }

    private GradientDrawable rounded(int color, int radius, int stroke) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(radius);
        if (stroke != color) shape.setStroke(dp(1), stroke);
        return shape;
    }

    private int dp(int value) { return (int) (value * getResources().getDisplayMetrics().density + 0.5f); }
}
