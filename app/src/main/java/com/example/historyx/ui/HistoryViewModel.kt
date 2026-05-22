package com.example.historyx.ui

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.historyx.data.HistoryEvent
import com.example.historyx.data.WikipediaService
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

sealed class HistoryUiState {
    object Idle : HistoryUiState()
    object Loading : HistoryUiState()
    data class Success(val events: List<HistoryEvent>) : HistoryUiState()
    data class Error(val message: String) : HistoryUiState()
}

class HistoryViewModel : ViewModel() {
    private val service = WikipediaService.create()

    private val _uiState = MutableStateFlow<HistoryUiState>(HistoryUiState.Idle)
    val uiState: StateFlow<HistoryUiState> = _uiState.asStateFlow()

    fun fetchEventsForMonth(month: Int, year: Int) {
        viewModelScope.launch {
            Log.d("HistoryViewModel", "Fetching events for $month/$year")
            _uiState.value = HistoryUiState.Loading
            try {
                val daysInMonth = when (month) {
                    2 -> if (year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)) 29 else 28
                    4, 6, 9, 11 -> 30
                    else -> 31
                }

                val deferreds = (1..daysInMonth).map { day ->
                    async {
                        try {
                            val response = service.getOnThisDay(month, day)
                            Log.d("HistoryViewModel", "Day $day fetched, events: ${response.events.size}")
                            response.events.filter { it.year == year }
                        } catch (e: Exception) {
                            Log.e("HistoryViewModel", "Error fetching day $day", e)
                            emptyList<HistoryEvent>()
                        }
                    }
                }
                
                val allEvents = deferreds.awaitAll().flatten()
                Log.d("HistoryViewModel", "Total events found: ${allEvents.size}")
                
                if (allEvents.isEmpty()) {
                    _uiState.value = HistoryUiState.Error("No events found for $month/$year.")
                } else {
                    _uiState.value = HistoryUiState.Success(allEvents)
                }
            } catch (e: Exception) {
                Log.e("HistoryViewModel", "General error", e)
                _uiState.value = HistoryUiState.Error(e.message ?: "Unknown error")
            }
        }
    }
}
