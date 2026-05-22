package com.example.historyx.data

import com.jakewharton.retrofit2.converter.kotlinx.serialization.asConverterFactory
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.Retrofit
import retrofit2.http.GET
import retrofit2.http.Path

import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.Response

interface WikipediaService {
    @GET("feed/onthisday/events/{month}/{day}")
    suspend fun getOnThisDay(
        @Path("month") month: Int,
        @Path("day") day: Int
    ): OnThisDayResponse

    companion object {
        private const val BASE_URL = "https://en.wikipedia.org/api/rest_v1/"

        private val json = Json {
            ignoreUnknownKeys = true
            coerceInputValues = true
        }

        fun create(): WikipediaService {
            val client = OkHttpClient.Builder()
                .addInterceptor { chain ->
                    val request = chain.request().newBuilder()
                        .header("User-Agent", "HistoryX/1.0 (educational history lookup app)")
                        .build()
                    chain.proceed(request)
                }
                .build()

            val contentType = "application/json".toMediaType()
            return Retrofit.Builder()
                .baseUrl(BASE_URL)
                .client(client)
                .addConverterFactory(json.asConverterFactory(contentType))
                .build()
                .create(WikipediaService::class.java)
        }
    }
}
