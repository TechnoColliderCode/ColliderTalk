package org.collidertalk.preview;

import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AccessibilityTest {
    @Test public void standardControlsHaveLabelsAndAreKeyboardFocusable() {
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.findViewById(android.R.id.content);
                TextView label = findLabel(root, "Server address");
                assertNotNull(label);
                View input = root.findViewById(label.getLabelFor());
                assertTrue(input instanceof EditText);
                assertTrue(input.isFocusable());
                assertEquals("android.widget.EditText", input.getAccessibilityClassName().toString());
                TextView connect = findLabel(root, "Connect");
                assertTrue(connect instanceof Button);
                assertTrue(connect.isFocusable());
                assertTrue(connect.isEnabled());
                assertFalse(findLabel(root, "Disconnect").isEnabled());
            });
        }
    }

    private TextView findLabel(View view, String label) {
        if (view instanceof TextView && label.contentEquals(((TextView) view).getText()))
            return (TextView) view;
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int child = 0; child < group.getChildCount(); child++) {
                TextView found = findLabel(group.getChildAt(child), label);
                if (found != null) return found;
            }
        }
        return null;
    }
}
