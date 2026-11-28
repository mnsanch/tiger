#!/bin/bash
# ============================================
# MarketPulse Start/Stop Script
# HackEPS 2026 - Best Use of Tiger Data
# ============================================

PROJECT_DIR="/home/albert/Documents/Trabajo/UNI/HackEPS26/TIGER/tiger/marketpulse"
UVICORN="$PROJECT_DIR/.venv/bin/uvicorn"
APP="app.main:app"
PORT=8000

echo "============================================"
echo "MarketPulse - HackEPS 2026"
echo "============================================"
echo ""

# Función: Ver estado
ver_estado() {
    if pgrep -f "uvicorn.*app.main" > /dev/null 2>&1; then
        echo "✅ MarketPulse ESTÁ CORRIENDO en el puerto $PORT"
        echo "   URL: http://localhost:$PORT"
    else
        echo "⏸️  MarketPulse DETENIDO"
    fi
}

# Función: Iniciar
iniciar() {
    echo "🟢 Iniciando MarketPulse..."
    echo "   Directorio: $PROJECT_DIR"
    echo "   Aplicación: $APP"
    
    # Entrar al directorio
    cd "$PROJECT_DIR" || {
        echo "❌ Error: No puedo entrar al directorio"
        return 1
    }
    
    # Iniciar uvicorn en background
    $UVICORN $APP --reload --port $PORT &
    local PID=$!
    
    # Esperar un momento y verificar
    sleep 3
    
    if pgrep -f "uvicorn.*app.main" > /dev/null 2>&1; then
        echo "✅ MarketPulse iniciado correctamente"
        echo "   PID: $PID"
        echo "   Accede a: http://localhost:$PORT"
    else
        echo "⚠️  Advertencia: El proceso pudo no haber iniciado correctamente"
        echo "   Revisa los errores arriba"
    fi
}

# Función: Detener
detener() {
    echo "🔴 Deteniendo MarketPulse..."
    
    # Intentar detener procesos uvicorn
    pkill -f "uvicorn.*app.main" 2>/dev/null
    
    # Verificar si se detuvo
    if pgrep -f "uvicorn.*app.main" > /dev/null 2>&1; then
        echo "⚠️  El proceso no se detuvo completamente"
        echo "   Intentando fuerza..."
        kill -9 $(pgrep -f "uvicorn.*app.main") 2>/dev/null
    fi
    
    # Esperar un momento
    sleep 1
    
    # Verificar estado final
    if pgrep -f "uvicorn.*app.main" > /dev/null 2>&1; then
        echo "❌ MarketPulse AÚN ESTÁ CORRIENDO"
        echo "   PID: $(pgrep -f 'uvicorn.*app.main')"
        echo "   Manual: kill -9 $(pgrep -f 'uvicorn.*app.main')"
    else
        echo "✅ MarketPulse detenido correctamente"
    fi
}

# Función: Reiniciar
reiniciar() {
    echo "🔄 Reiniciando MarketPulse..."
    detener
    sleep 1
    iniciar
}

# Menú principal
case "$1" in
    start)
        iniciar
        ;;
    stop)
        detener
        ;;
    restart)
        reiniciar
        ;;
    status)
        ver_estado
        ;;
    *)
        echo "Uso: $0 {start|stop|restart|status}"
        echo ""
        echo "Comandos:"
        echo "  start  - Iniciar MarketPulse"
        echo "  stop   - Detener MarketPulse"
        echo "  restart- Reiniciar MarketPulse"
        echo "  status - Ver estado actual"
        echo ""
        echo "Ejemplos:"
        echo "  $0 start"
        echo "  $0 stop"
        echo "  $0 status"
        ;;
esac

echo ""
echo "============================================"
