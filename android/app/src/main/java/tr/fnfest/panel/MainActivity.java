package tr.fnfest.panel;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * FNFest Panel - panelin kendisini (web arayuzu) uygulama icinde acar.
 * Ilk acilista panel adresi sorulur ve saklanir.
 * Panel disindaki linkler (Epic girisi, GitHub) telefonun tarayicisinda acilir.
 */
public class MainActivity extends Activity {

    private static final String BASLANGIC = "file:///android_asset/baslangic.html";
    private WebView web;
    private SharedPreferences ayar;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        ayar = getSharedPreferences("panel", MODE_PRIVATE);

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#061521"));
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setSupportMultipleWindows(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setAllowFileAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " FNFestPanelApp/1.0");

        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);

        web.addJavascriptInterface(new Kopru(), "Android");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (panelinMi(u)) return false;
                disariAc(u);
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();
            }
        });
        web.setDownloadListener((url, ua, cd, mime, len) -> disariAc(Uri.parse(url)));

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState);
        } else {
            String adres = ayar.getString("adres", "");
            web.loadUrl(adres.isEmpty() ? BASLANGIC : adres);
        }
    }

    private boolean panelinMi(Uri u) {
        if ("file".equals(u.getScheme())) return u.toString().startsWith("file:///android_asset/");
        String adres = ayar.getString("adres", "");
        if (adres.isEmpty() || u.getHost() == null) return false;
        Uri p = Uri.parse(adres);
        return u.getHost().equalsIgnoreCase(p.getHost()) && "https".equals(u.getScheme());
    }

    private void disariAc(Uri u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (Exception ignored) {
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    /** Web arayuzunun cagirabildigi fonksiyonlar: window.Android.xxx() */
    private class Kopru {
        @JavascriptInterface
        public void kaydet(String adres) {
            String temiz = adres.trim();
            if (!temiz.startsWith("https://")) return;
            ayar.edit().putString("adres", temiz).apply();
            runOnUiThread(() -> web.loadUrl(temiz));
        }

        @JavascriptInterface
        public void adresDegistir() {
            ayar.edit().remove("adres").apply();
            runOnUiThread(() -> {
                web.clearHistory();
                web.loadUrl(BASLANGIC);
            });
        }

        @JavascriptInterface
        public void disAc(String url) {
            disariAc(Uri.parse(url));
        }

        @JavascriptInterface
        public void renk(String hex) {
            runOnUiThread(() -> {
                try {
                    int c = Color.parseColor(hex);
                    Window w = getWindow();
                    w.setStatusBarColor(c);
                    w.setNavigationBarColor(c);
                    web.setBackgroundColor(c);
                    // koyu zeminde acik ikonlar
                    w.getDecorView().setSystemUiVisibility(0);
                } catch (IllegalArgumentException ignored) {
                }
            });
        }

        @JavascriptInterface
        public String adres() {
            return ayar.getString("adres", "");
        }
    }
}
