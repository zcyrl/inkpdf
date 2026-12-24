# PDFBox uses reflection-free explicit code; keep its public API for safety.
-keep class org.apache.pdfbox.** { *; }
-dontwarn org.apache.pdfbox.**
-dontwarn com.google.mlkit.**
